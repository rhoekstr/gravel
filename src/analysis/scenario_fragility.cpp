#include "gravel/analysis/scenario_fragility.h"
#include "gravel/simplify/bridges.h"
#include "gravel/core/geo_math.h"
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <limits>
#include <span>
#include <stdexcept>
#include <unordered_set>
#include <utility>
#include <vector>

namespace gravel {

namespace {

struct Box {
    double min_lat = std::numeric_limits<double>::infinity();
    double max_lat = -std::numeric_limits<double>::infinity();
    double min_lon = std::numeric_limits<double>::infinity();
    double max_lon = -std::numeric_limits<double>::infinity();

    void add(const Coord& c) {
        min_lat = std::min(min_lat, c.lat);
        max_lat = std::max(max_lat, c.lat);
        min_lon = std::min(min_lon, c.lon);
        max_lon = std::max(max_lon, c.lon);
    }
    // An empty box (no points added) overlaps nothing.
    bool overlaps(const Box& o) const {
        return min_lat <= o.max_lat && o.min_lat <= max_lat && min_lon <= o.max_lon &&
               o.min_lon <= max_lon;
    }
};

// A polygon ring with its sides bucketed into latitude bands, so that testing one road segment
// looks only at nearby sides. Hazard polygons can have tens of thousands of vertices.
class RingIndex {
public:
    explicit RingIndex(const std::vector<Coord>& ring) {
        if (ring.size() < 3) return;
        const Coord &first = ring.front(), &last = ring.back();
        const bool closed = first.lat == last.lat && first.lon == last.lon;
        const std::size_t sides = closed ? ring.size() - 1 : ring.size();
        for (const Coord& c : ring) box_.add(c);

        const std::size_t bands = std::clamp<std::size_t>(sides / 4, 1, 4096);
        const double height = box_.max_lat - box_.min_lat;
        scale_ = height > 0.0 ? static_cast<double>(bands) / height : 0.0;
        bands_.resize(bands);
        for (std::size_t i = 0; i < sides; ++i) {
            const Coord &a = ring[i], &b = ring[(i + 1) % ring.size()];
            const auto [lo, hi] = std::minmax(a.lat, b.lat);
            for (std::size_t k = band_of(lo); k <= band_of(hi); ++k) bands_[k].push_back({a, b});
        }
    }

    const Box& box() const { return box_; }

    // True if the polyline touches the polygon (interior or boundary).
    bool touches(std::span<const Coord> line) const {
        if (bands_.empty() || line.empty()) return false;
        // A line that never meets the ring is entirely inside or entirely outside.
        if (contains(line.front())) return true;
        for (std::size_t i = 0; i + 1 < line.size(); ++i) {
            if (crosses_ring(line[i], line[i + 1])) return true;
        }
        return false;
    }

private:
    struct Side { Coord a, b; };
    Box box_;
    double scale_ = 0.0;
    std::vector<std::vector<Side>> bands_;

    // Monotone in lat, so a side is always filed under every band its latitude range covers.
    std::size_t band_of(double lat) const {
        const double k = std::floor((lat - box_.min_lat) * scale_);
        if (!(k > 0.0)) return 0;  // also catches NaN
        return std::min(static_cast<std::size_t>(k), bands_.size() - 1);
    }

    // Same ray cast as point_in_polygon, restricted to the sides in the point's band.
    bool contains(const Coord& p) const {
        if (p.lat < box_.min_lat || p.lat > box_.max_lat || p.lon < box_.min_lon ||
            p.lon > box_.max_lon) {
            return false;
        }
        bool inside = false;
        for (const auto& [vj, vi] : bands_[band_of(p.lat)]) {
            if (((vi.lat > p.lat) != (vj.lat > p.lat)) &&
                (p.lon < (vj.lon - vi.lon) * (p.lat - vi.lat) / (vj.lat - vi.lat) + vi.lon)) {
                inside = !inside;
            }
        }
        return inside;
    }

    bool crosses_ring(const Coord& p, const Coord& q) const {
        Box seg;
        seg.add(p);
        seg.add(q);
        if (!seg.overlaps(box_)) return false;
        for (std::size_t k = band_of(seg.min_lat); k <= band_of(seg.max_lat); ++k) {
            for (const auto& [a, b] : bands_[k]) {
                if (std::max(a.lon, b.lon) < seg.min_lon || std::min(a.lon, b.lon) > seg.max_lon) {
                    continue;
                }
                if (segments_intersect(p, q, a, b)) return true;
            }
        }
        return false;
    }
};

// Every edge as a polyline: its stored geometry if there is any, else the straight segment between
// its endpoints. Edges without coordinates have an empty line and touch nothing.
class EdgeLines {
public:
    EdgeLines(const ArrayGraph& graph, const EdgeGeometry* geometry)
        : geometry_(geometry && !geometry->empty() ? geometry : nullptr) {
        const auto& offsets = graph.raw_offsets();
        const auto& targets = graph.raw_targets();
        const auto& coords = graph.raw_coords();
        const auto m = static_cast<uint32_t>(targets.size());
        if (geometry_ && geometry_->edge_count() != m) {
            throw std::invalid_argument(
                "edge geometry must have one polyline per graph edge (CSR order)");
        }
        boxes_.resize(m);
        straight_.resize(coords.empty() ? 0 : 2 * static_cast<std::size_t>(m));
        for (uint32_t u = 0; u < graph.node_count(); ++u) {
            for (uint32_t e = offsets[u]; e < offsets[u + 1]; ++e) {
                if (!coords.empty()) {
                    straight_[2 * std::size_t{e}] = coords[u];
                    straight_[2 * std::size_t{e} + 1] = coords[targets[e]];
                }
                for (const Coord& c : line(e)) boxes_[e].add(c);
            }
        }
    }

    const Box& box(uint32_t e) const { return boxes_[e]; }

    std::span<const Coord> line(uint32_t e) const {
        if (geometry_) {
            const auto pts = geometry_->points_for(e);
            if (pts.size() >= 2) return pts;
        }
        if (straight_.empty()) return {};
        return {straight_.data() + 2 * std::size_t{e}, 2};
    }

private:
    const EdgeGeometry* geometry_;
    std::vector<Coord> straight_;
    std::vector<Box> boxes_;
};

// Which parts of each edge a hazard can reach: everything except the parts flagged as elevated.
class Ground {
public:
    Ground(const ArrayGraph& graph, const EdgeGeometry* geometry, std::span<const uint8_t> elevated) {
        if (elevated.empty()) return;
        const auto m = static_cast<uint32_t>(graph.raw_targets().size());
        if (elevated.size() == m) {
            spared_.assign(elevated.begin(), elevated.end());
            return;
        }
        if (!geometry || geometry->edge_count() != m || elevated.size() != geometry->points.size()) {
            throw std::invalid_argument(
                "elevated must have one flag per graph edge (CSR order) or one per point of the "
                "edge geometry");
        }
        geometry_ = geometry;
        flags_ = elevated;
        spared_.resize(m);
        for (uint32_t e = 0; e < m; ++e) {
            const auto f = flags_for(e);  // one per piece of road
            spared_[e] = !f.empty() && std::ranges::all_of(f, [](uint8_t x) { return x != 0; });
        }
    }

    // True if the whole edge is elevated.
    bool spared(uint32_t e) const { return !spared_.empty() && spared_[e] != 0; }

    // True if a part of edge `e` that is not elevated touches the ring. `line` is its polyline.
    bool touches(const RingIndex& ring, uint32_t e, std::span<const Coord> line) const {
        if (spared(e)) return false;
        const auto f = geometry_ ? flags_for(e) : std::span<const uint8_t>{};
        if (f.empty()) return ring.touches(line);
        for (std::size_t i = 0; i < f.size();) {
            if (f[i]) {
                ++i;
                continue;
            }
            std::size_t end = i;
            while (end < f.size() && !f[end]) ++end;
            if (ring.touches(line.subspan(i, end - i + 1))) return true;
            i = end;
        }
        return false;
    }

private:
    const EdgeGeometry* geometry_ = nullptr;  // set only for per-point flags
    std::span<const uint8_t> flags_;
    std::vector<uint8_t> spared_;

    // One flag per piece of edge `e`'s polyline (its last point starts no piece).
    std::span<const uint8_t> flags_for(uint32_t e) const {
        const uint32_t begin = geometry_->offsets[e], end = geometry_->offsets[e + 1];
        return end - begin < 2 ? std::span<const uint8_t>{} : flags_.subspan(begin, end - begin - 1);
    }
};

}  // namespace

std::vector<std::pair<NodeID, NodeID>> edges_in_polygon(
    const ArrayGraph& graph,
    const Polygon& polygon,
    HazardRule rule,
    const EdgeGeometry* geometry,
    std::span<const uint8_t> elevated) {

    std::vector<std::pair<NodeID, NodeID>> result;
    const Ground ground(graph, geometry, elevated);
    if (rule == HazardRule::INTERSECTS) {
        const EdgeLines lines(graph, geometry);
        const RingIndex ring(polygon.vertices);
        const auto& offsets = graph.raw_offsets();
        const auto& targets = graph.raw_targets();
        for (NodeID u = 0; u < graph.node_count(); ++u) {
            for (uint32_t e = offsets[u]; e < offsets[u + 1]; ++e) {
                if (ring.box().overlaps(lines.box(e)) && ground.touches(ring, e, lines.line(e))) {
                    result.push_back({u, targets[e]});
                }
            }
        }
        return result;
    }

    NodeID n = graph.node_count();

    // Pre-compute which nodes are inside the polygon
    std::vector<bool> inside(n, false);
    for (NodeID v = 0; v < n; ++v) {
        auto coord = graph.node_coordinate(v);
        if (coord && point_in_polygon(*coord, polygon.vertices)) {
            inside[v] = true;
        }
    }

    // Collect edges where both endpoints are inside
    for (NodeID u = 0; u < n; ++u) {
        if (!inside[u]) continue;
        const auto& targets = graph.raw_targets();
        for (uint32_t e = graph.raw_offsets()[u]; e < graph.raw_offsets()[u + 1]; ++e) {
            if (inside[targets[e]] && !ground.spared(e)) {
                result.push_back({u, targets[e]});
            }
        }
    }

    return result;
}

ScenarioResult scenario_fragility(
    const ArrayGraph& graph,
    const ContractionResult& ch,
    const ShortcutIndex& idx,
    const ScenarioConfig& config) {

    ScenarioResult result;

    // Determine blocked edges
    auto blocked = config.blocked_edges;
    if (blocked.empty() && !config.hazard_footprint.vertices.empty()) {
        blocked = edges_in_polygon(graph, config.hazard_footprint, config.hazard_rule,
                                   &config.edge_geometry, config.elevated);
    }
    result.edges_blocked = static_cast<uint32_t>(blocked.size());

    // Check how many blocked edges are bridges
    auto bridges = find_bridges(graph);
    std::unordered_set<uint64_t> bridge_set;
    for (const auto& [u, v] : bridges.bridges) {
        bridge_set.insert(ContractionResult::pack_edge(u, v));
        bridge_set.insert(ContractionResult::pack_edge(v, u));
    }
    for (const auto& [u, v] : blocked) {
        if (bridge_set.count(ContractionResult::pack_edge(u, v))) {
            result.bridges_blocked++;
        }
    }
    // Deduplicate bridge count (each undirected bridge may appear twice in directed blocked list)
    result.bridges_blocked /= 2;

    // Step 1: Compute baseline fragility
    result.baseline = county_fragility_index(graph, ch, idx, config.baseline);

    // Step 2: Compute scenario fragility using BlockedCHQuery fast path.
    // Instead of rebuilding the graph and CH from scratch, we pass the
    // blocked edges through to county_fragility_index which uses
    // BlockedCHQuery internally for route fragility queries.
    CountyFragilityConfig scenario_config = config.baseline;
    scenario_config.blocked_edges = blocked;
    result.scenario = county_fragility_index(graph, ch, idx, scenario_config);

    // Step 3: Compute deltas
    result.delta_composite = result.scenario.composite_index - result.baseline.composite_index;
    if (result.baseline.composite_index > 0.0) {
        result.relative_change = result.delta_composite / result.baseline.composite_index;
    }

    return result;
}

std::vector<double> hazard_edge_probabilities(
    const ArrayGraph& graph,
    const std::vector<std::pair<Polygon, double>>& zones,
    double baseline,
    HazardRule rule,
    const EdgeGeometry* geometry,
    std::span<const uint8_t> elevated) {
    const uint32_t n = graph.node_count();
    const auto& offsets = graph.raw_offsets();
    const auto& targets = graph.raw_targets();
    const uint32_t m = static_cast<uint32_t>(targets.size());
    std::vector<double> probs(m, baseline);
    const Ground ground(graph, geometry, elevated);

    if (rule == HazardRule::INTERSECTS) {
        const EdgeLines lines(graph, geometry);
        for (const auto& [polygon, prob] : zones) {
            const RingIndex ring(polygon.vertices);
            for (uint32_t e = 0; e < m; ++e) {
                if (prob > probs[e] && ring.box().overlaps(lines.box(e)) &&
                    ground.touches(ring, e, lines.line(e))) {
                    probs[e] = prob;
                }
            }
        }
        return probs;
    }

    // Per-edge source (implicit from the CSR offset array).
    std::vector<uint32_t> src(m);
    for (uint32_t u = 0; u < n; ++u) {
        for (uint32_t e = offsets[u]; e < offsets[u + 1]; ++e) src[e] = u;
    }

    std::vector<char> tested(n, 0);
    std::vector<char> inside(n, 0);
    for (const auto& [polygon, prob] : zones) {
        if (polygon.vertices.empty()) continue;
        double min_lat = std::numeric_limits<double>::infinity();
        double max_lat = -std::numeric_limits<double>::infinity();
        double min_lon = std::numeric_limits<double>::infinity();
        double max_lon = -std::numeric_limits<double>::infinity();
        for (const Coord& v : polygon.vertices) {
            min_lat = std::min(min_lat, v.lat);
            max_lat = std::max(max_lat, v.lat);
            min_lon = std::min(min_lon, v.lon);
            max_lon = std::max(max_lon, v.lon);
        }
        std::fill(tested.begin(), tested.end(), 0);
        auto node_inside = [&](uint32_t node) -> bool {
            if (tested[node]) return inside[node] != 0;
            tested[node] = 1;
            auto c = graph.node_coordinate(node);
            bool r = c && c->lat >= min_lat && c->lat <= max_lat && c->lon >= min_lon &&
                     c->lon <= max_lon && point_in_polygon(*c, polygon.vertices);
            inside[node] = r ? 1 : 0;
            return r;
        };
        for (uint32_t e = 0; e < m; ++e) {
            if (prob > probs[e] && !ground.spared(e) && node_inside(src[e]) &&
                node_inside(targets[e])) {
                probs[e] = prob;
            }
        }
    }
    return probs;
}

}  // namespace gravel
