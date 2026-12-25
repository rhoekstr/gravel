#include "gravel/core/edge_geometry.h"

#include <cmath>
#include <cstddef>
#include <cstdint>
#include <span>
#include <utility>
#include <vector>

namespace gravel {
namespace {

// Perpendicular distance from p to segment a-b, treating (lon, lat) as a plane (fine for the
// small spans involved in visualization downscaling).
double perp_distance(const Coord& p, const Coord& a, const Coord& b) {
    const double dx = b.lon - a.lon, dy = b.lat - a.lat;
    const double len2 = dx * dx + dy * dy;
    double px = a.lon, py = a.lat;
    if (len2 > 0.0) {
        double t = ((p.lon - a.lon) * dx + (p.lat - a.lat) * dy) / len2;
        t = t < 0.0 ? 0.0 : (t > 1.0 ? 1.0 : t);
        px = a.lon + t * dx;
        py = a.lat + t * dy;
    }
    const double ex = p.lon - px, ey = p.lat - py;
    return std::sqrt(ex * ex + ey * ey);
}

// Douglas-Peucker: indices of the endpoints and of any vertex farther than `tol` from the running
// chord. With `elevated` flags (one per point, or none), points where the flag changes are kept too.
std::vector<size_t> douglas_peucker(std::span<const Coord> pts, std::span<const uint8_t> elevated,
                                    double tol) {
    const size_t n = pts.size();
    if (n == 0) return {};
    std::vector<char> keep(n, 0);
    keep[0] = keep[n - 1] = 1;
    std::vector<std::pair<size_t, size_t>> stack;
    size_t start = 0;
    if (!elevated.empty()) {
        for (size_t i = 1; i + 1 < n; ++i) {
            if ((elevated[i] != 0) != (elevated[i - 1] != 0)) {
                keep[i] = 1;
                stack.push_back({start, i});
                start = i;
            }
        }
    }
    stack.push_back({start, n - 1});
    while (!stack.empty()) {
        auto [lo, hi] = stack.back();
        stack.pop_back();
        double dmax = 0.0;
        size_t idx = lo;
        for (size_t i = lo + 1; i < hi; ++i) {
            double d = perp_distance(pts[i], pts[lo], pts[hi]);
            if (d > dmax) {
                dmax = d;
                idx = i;
            }
        }
        if (dmax > tol) {
            keep[idx] = 1;
            stack.push_back({lo, idx});
            stack.push_back({idx, hi});
        }
    }
    std::vector<size_t> out;
    for (size_t i = 0; i < n; ++i) {
        if (keep[i]) out.push_back(i);
    }
    return out;
}

}  // namespace

EdgeGeometry simplify_edge_geometry(const EdgeGeometry& geometry, double tolerance) {
    if (geometry.empty() || tolerance <= 0.0) return geometry;
    EdgeGeometry out;
    const uint32_t e_count = geometry.edge_count();
    out.offsets.reserve(e_count + 1);
    out.offsets.push_back(0);
    for (uint32_t e = 0; e < e_count; ++e) {
        const auto pts = geometry.points_for(e);
        std::span<const uint8_t> elevated;
        if (!geometry.elevated.empty()) {
            elevated = {geometry.elevated.data() + geometry.offsets[e], pts.size()};
        }
        for (const size_t i : douglas_peucker(pts, elevated, tolerance)) {
            out.points.push_back(pts[i]);
            if (!elevated.empty()) out.elevated.push_back(elevated[i]);
        }
        out.offsets.push_back(static_cast<uint32_t>(out.points.size()));
    }
    return out;
}

}  // namespace gravel
