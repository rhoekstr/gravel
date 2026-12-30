#include <pybind11/pybind11.h>
#include <pybind11/functional.h>
#include <pybind11/stl.h>
#include <pybind11/numpy.h>
#include "gravel/core/types.h"
#include "gravel/core/array_graph.h"
#include "gravel/core/csv_graph.h"
#include "gravel/core/graph_serialization.h"
#include "gravel/core/dijkstra.h"
#include "gravel/ch/contraction.h"
#include "gravel/ch/ch_query.h"
#include "gravel/ch/ch_serialization.h"
#include "gravel/validation/validator.h"
#include "gravel/validation/synthetic_graphs.h"
#include "gravel/fragility/fragility_result.h"
#include "gravel/ch/shortcut_index.h"
#include "gravel/fragility/route_fragility.h"
#include "gravel/fragility/edge_fragility.h"
#include "gravel/ch/blocked_ch_query.h"
#include "gravel/fragility/via_path.h"
#include "gravel/fragility/hershberger_suri.h"
#include "gravel/fragility/bernstein_approx.h"
#include "gravel/validation/fragility_validator.h"
#include "gravel/core/subgraph.h"
#include "gravel/analysis/algebraic_connectivity.h"
#include "gravel/analysis/betweenness.h"
#include "gravel/analysis/network_disruption.h"
#include "gravel/core/edge_geometry.h"
#include "gravel/core/graph_build.h"
#include "gravel/analysis/kirchhoff.h"
#include "gravel/analysis/natural_connectivity.h"
#include "gravel/analysis/county_fragility.h"
#include "gravel/analysis/od_sampling.h"
#include "gravel/ch/landmarks.h"
#include "gravel/fragility/fragility_filter.h"
#include "gravel/analysis/location_fragility.h"
#include "gravel/geo/elevation.h"
#include "gravel/analysis/closure_risk.h"
#include "gravel/simplify/simplify.h"
#include "gravel/core/edge_labels.h"
#include "gravel/snap/snapper.h"
#include "gravel/simplify/bridge_classification.h"
#include "gravel/analysis/scenario_fragility.h"
#include "gravel/analysis/uncertainty.h"
#include "gravel/geo/edge_confidence.h"
#include "gravel/analysis/tiled_fragility.h"
#include "gravel/analysis/progressive_fragility.h"
#include "gravel/core/edge_sampler.h"
#include "gravel/core/incremental_sssp.h"
#include "gravel/core/removal_distances.h"
#include "gravel/geo/region_assignment.h"
#include "gravel/geo/geojson_loader.h"
#include "gravel/geo/boundary_nodes.h"
#include "gravel/datasets/tiger_loader.h"
#include "gravel/datasets/osm_graph.h"
#include "gravel/datasets/catalog.h"
#include "gravel/datasets/net_gridsfm.h"
#include "gravel/datasets/net_opfdata.h"
#include "gravel/datasets/net_caida.h"
#include "gravel/datasets/net_openflights.h"
#include "gravel/datasets/net_gtfs.h"
#include "gravel/geo/border_edges.h"
#include "gravel/geo/graph_coarsening.h"
#include "gravel/geo/region_serialization.h"
#include "gravel/simplify/reduced_graph.h"
#include "gravel/fragility/inter_region_fragility.h"
#include "gravel/geo/geography_skeleton.h"
#include "gravel/core/edge_metadata.h"
#include "gravel/geo/capacity.h"
#include "gravel/analysis/failure_sampler.h"
#include "gravel/analysis/stochastic_fragility.h"
#include "gravel/analysis/cascade_fragility.h"
#include "gravel/io/geojson_output.h"
#include "gravel/io/arrow_output.h"

#ifdef GRAVEL_HAS_OPENMP
#include <omp.h>
#endif

namespace py = pybind11;
using namespace gravel;

namespace {

// A file or folder path from Python: text, or anything with __fspath__ such as pathlib.Path.
struct FilePath {
    std::string value;
    operator const std::string&() const { return value; }
};

}  // namespace

namespace pybind11::detail {
template <>
struct type_caster<FilePath> {
    PYBIND11_TYPE_CASTER(FilePath, const_name("str | os.PathLike"));

    bool load(handle src, bool convert) {
        object path = reinterpret_steal<object>(PyOS_FSPath(src.ptr()));
        if (!path) {  // not a path: let pybind11 raise its usual TypeError
            PyErr_Clear();
            return false;
        }
        make_caster<std::string> text;
        if (!text.load(path, convert)) return false;
        value.value = cast_op<std::string&&>(std::move(text));
        return true;
    }
};
}  // namespace pybind11::detail

namespace {

// A text setting that holds a path: set it with text or a Path, read it back as text.
template <typename Class, typename Config>
void def_path(Class& cls, const char* name, std::string Config::*member) {
    cls.def_property(
        name, [member](const Config& c) { return c.*member; },
        [member](Config& c, const FilePath& path) { c.*member = path.value; });
}

// Elevated-road flags from Python: None = not given. An empty array is an error, not "none", since
// it usually comes from an EdgeGeometry that was built without elevated_edges.
std::vector<uint8_t> elevated_flags(
    const std::optional<py::array_t<bool, py::array::c_style | py::array::forcecast>>& flags) {
    if (!flags) return {};
    if (flags->ndim() != 1) throw py::value_error("elevated flags must be a 1-D array");
    if (flags->size() == 0) {
        throw py::value_error(
            "elevated flags are empty; pass None for no flags. EdgeGeometry.elevated is filled only "
            "when SimplificationConfig.elevated_edges was set");
    }
    return {flags->data(), flags->data() + flags->size()};
}

py::array_t<bool> flags_to_numpy(const std::vector<uint8_t>& flags) {
    py::array_t<bool> out(static_cast<py::ssize_t>(flags.size()));
    std::transform(flags.begin(), flags.end(), out.mutable_data(), [](uint8_t f) { return f != 0; });
    return out;
}

using OptionalFlags = std::optional<py::array_t<bool, py::array::c_style | py::array::forcecast>>;

}  // namespace

PYBIND11_MODULE(_gravel, m) {
    m.doc() = "Gravel: Graph Routing and Vulnerability Analysis Library";

    // RouteResult
    py::class_<RouteResult>(m, "RouteResult")
        .def_readonly("distance", &RouteResult::distance)
        .def_readonly("path", &RouteResult::path)
        .def("__repr__", [](const RouteResult& r) {
            if (r.distance == INF_WEIGHT) return std::string("RouteResult(no path)");
            return "RouteResult(distance=" + std::to_string(r.distance)
                   + ", path_len=" + std::to_string(r.path.size()) + ")";
        });

    // ValidationReport
    py::class_<ValidationReport>(m, "ValidationReport")
        .def_readonly("passed", &ValidationReport::passed)
        .def_readonly("pairs_tested", &ValidationReport::pairs_tested)
        .def_readonly("mismatches", &ValidationReport::mismatches)
        .def_readonly("max_absolute_error", &ValidationReport::max_absolute_error)
        .def("__repr__", [](const ValidationReport& r) {
            return "ValidationReport(passed=" + std::string(r.passed ? "True" : "False")
                   + ", tested=" + std::to_string(r.pairs_tested)
                   + ", mismatches=" + std::to_string(r.mismatches) + ")";
        });

    // ArrayGraph (exposed as "Graph")
    py::class_<ArrayGraph, std::shared_ptr<ArrayGraph>>(m, "Graph")
        .def(py::init([](py::array_t<uint32_t> py_offsets,
                         py::array_t<uint32_t> py_targets,
                         py::array_t<double> py_weights) {
            auto off = py_offsets.unchecked<1>();
            auto tgt = py_targets.unchecked<1>();
            auto wgt = py_weights.unchecked<1>();

            if (tgt.shape(0) != wgt.shape(0)) {
                throw std::runtime_error("targets and weights must have same length");
            }

            std::vector<uint32_t> offsets(off.shape(0));
            for (py::ssize_t i = 0; i < off.shape(0); ++i) offsets[i] = off(i);

            std::vector<NodeID> targets(tgt.shape(0));
            std::vector<Weight> weights(wgt.shape(0));
            for (py::ssize_t i = 0; i < tgt.shape(0); ++i) {
                targets[i] = tgt(i);
                weights[i] = wgt(i);
            }

            return std::make_shared<ArrayGraph>(std::move(offsets), std::move(targets), std::move(weights));
        }), py::arg("offsets"), py::arg("targets"), py::arg("weights"),
           "Create graph from CSR arrays (offsets, targets, weights)")

        .def_static("from_csv", [](const FilePath& path,
                                    const std::string& source_col,
                                    const std::string& target_col,
                                    const std::string& weight_col,
                                    bool bidirectional) -> std::shared_ptr<ArrayGraph> {
            CSVConfig cfg;
            cfg.path = path.value;
            cfg.source_col = source_col;
            cfg.target_col = target_col;
            cfg.weight_col = weight_col;
            cfg.bidirectional = bidirectional;
            return load_csv_graph(cfg);
        }, py::arg("path"),
           py::arg("source_col") = "source",
           py::arg("target_col") = "target",
           py::arg("weight_col") = "weight",
           py::arg("bidirectional") = false)

        .def_static("from_edges", [](uint32_t num_nodes, py::list edge_list) {
            std::vector<Edge> edges;
            for (auto item : edge_list) {
                auto t = item.cast<py::tuple>();
                edges.push_back({t[0].cast<NodeID>(), t[1].cast<NodeID>(),
                                 t[2].cast<Weight>()});
            }
            return std::make_shared<ArrayGraph>(num_nodes, std::move(edges));
        }, py::arg("num_nodes"), py::arg("edges"),
           "Create from list of (source, target, weight) tuples")

        .def_static("from_coo", [](NodeID num_nodes,
                                    py::array_t<uint32_t> py_sources,
                                    py::array_t<uint32_t> py_targets,
                                    py::array_t<double> py_weights,
                                    py::object py_coords) -> std::shared_ptr<ArrayGraph> {
            auto s = py_sources.unchecked<1>();
            auto t = py_targets.unchecked<1>();
            auto w = py_weights.unchecked<1>();
            const py::ssize_t e = s.shape(0);
            if (t.shape(0) != e || w.shape(0) != e) {
                throw std::runtime_error("sources, targets, weights must have equal length");
            }
            // Counting sort by source into CSR (mirrors OSM/CSV graph construction).
            std::vector<uint32_t> offsets(num_nodes + 1, 0);
            for (py::ssize_t i = 0; i < e; ++i) {
                NodeID src = s(i);
                if (src >= num_nodes) throw std::runtime_error("source id >= num_nodes");
                offsets[src + 1]++;
            }
            for (NodeID i = 1; i <= num_nodes; ++i) offsets[i] += offsets[i - 1];
            std::vector<NodeID> targets(e);
            std::vector<Weight> weights(e);
            auto pos = offsets;
            for (py::ssize_t i = 0; i < e; ++i) {
                uint32_t idx = pos[s(i)]++;
                targets[idx] = t(i);
                weights[idx] = w(i);
            }
            std::vector<Coord> coords;
            if (!py_coords.is_none()) {
                auto c = py_coords.cast<py::array_t<double>>();
                auto cc = c.unchecked<2>();
                if (cc.shape(0) != static_cast<py::ssize_t>(num_nodes) || cc.shape(1) != 2) {
                    throw std::runtime_error("coords must have shape (num_nodes, 2)");
                }
                coords.resize(num_nodes);
                for (NodeID i = 0; i < num_nodes; ++i) coords[i] = {cc(i, 0), cc(i, 1)};
            }
            return std::make_shared<ArrayGraph>(std::move(offsets), std::move(targets),
                                                std::move(weights), std::move(coords));
        }, py::arg("num_nodes"), py::arg("sources"), py::arg("targets"), py::arg("weights"),
           py::arg("coords") = py::none(),
           "Build a graph from COO arrays (sources, targets, weights) plus an optional "
           "(N, 2) [lat, lon] coordinate array. Each row is one direction of travel, so list a "
           "two-way road twice. The graph groups edges by source, so to_coo() and every per-edge "
           "array follow that order, not the order given here.")

        .def_static("load", [](const FilePath& path) -> std::shared_ptr<ArrayGraph> {
            return load_graph(path);
        }, py::arg("path"))

        .def("save", [](const ArrayGraph& g, const FilePath& path) {
            save_graph(g, path);
        }, py::arg("path"))

        .def_property_readonly("node_count", &ArrayGraph::node_count)
        .def_property_readonly("edge_count", &ArrayGraph::edge_count)

        .def_property_readonly("has_coordinates", [](const ArrayGraph& g) {
            return !g.raw_coords().empty();
        }, "True if per-node (lat, lon) coordinates are available (e.g. from OSM).")

        .def("node_coordinates", [](const ArrayGraph& g) -> py::array_t<double> {
            const auto& coords = g.raw_coords();
            const auto n = static_cast<py::ssize_t>(coords.size());
            py::array_t<double> arr({n, py::ssize_t{2}});
            auto a = arr.mutable_unchecked<2>();
            for (py::ssize_t i = 0; i < n; ++i) {
                a(i, 0) = coords[i].lat;
                a(i, 1) = coords[i].lon;
            }
            return arr;
        }, "Per-node coordinates as an (N, 2) array of [lat, lon]. "
           "Returns a (0, 2) array when the graph has no coordinates.")

        .def("to_coo", [](const ArrayGraph& g) -> py::tuple {
            const auto& offsets = g.raw_offsets();
            const auto& targets = g.raw_targets();
            const auto& weights = g.raw_weights();
            const auto e = static_cast<py::ssize_t>(targets.size());
            py::array_t<uint32_t> srcs(e), tgts(e);
            py::array_t<double> wts(e);
            auto s = srcs.mutable_unchecked<1>();
            auto t = tgts.mutable_unchecked<1>();
            auto w = wts.mutable_unchecked<1>();
            const NodeID n = g.node_count();
            for (NodeID u = 0; u < n; ++u) {
                for (uint32_t k = offsets[u]; k < offsets[u + 1]; ++k) {
                    s(static_cast<py::ssize_t>(k)) = u;
                    t(static_cast<py::ssize_t>(k)) = targets[k];
                    w(static_cast<py::ssize_t>(k)) = weights[k];
                }
            }
            return py::make_tuple(srcs, tgts, wts);
        }, "Edges in coordinate (COO) form: (sources, targets, weights) as three "
           "parallel arrays in CSR edge order. Mirrors the order of metadata tags.")

        .def("__repr__", [](const ArrayGraph& g) {
            return "Graph(nodes=" + std::to_string(g.node_count())
                   + ", edges=" + std::to_string(g.edge_count()) + ")";
        });

    // ContractionResult (exposed as "CH")
    py::class_<ContractionResult>(m, "CH")
        .def_readonly("num_nodes", &ContractionResult::num_nodes)
        .def("save", [](const ContractionResult& ch, const FilePath& path) {
            save_ch(ch, path);
        }, py::arg("path"))
        .def_static("load", [](const FilePath& path) {
            return load_ch(path);
        }, py::arg("path"))
        .def("__repr__", [](const ContractionResult& ch) {
            return "CH(nodes=" + std::to_string(ch.num_nodes)
                   + ", up_edges=" + std::to_string(ch.up_targets.size())
                   + ", down_edges=" + std::to_string(ch.down_targets.size()) + ")";
        });

    // CHQuery
    py::class_<CHQuery>(m, "CHQuery")
        .def(py::init<const ContractionResult&>(), py::arg("ch"),
             py::keep_alive<1, 2>())  // CHQuery keeps CH alive
        .def("route", static_cast<RouteResult (CHQuery::*)(NodeID, NodeID) const>(&CHQuery::route),
             py::arg("source"), py::arg("target"))
        .def("distance", static_cast<Weight (CHQuery::*)(NodeID, NodeID) const>(&CHQuery::distance),
             py::arg("source"), py::arg("target"))
        .def("distance_matrix", [](const CHQuery& q,
                                    const std::vector<NodeID>& origins,
                                    const std::vector<NodeID>& destinations) {
            auto flat = q.distance_matrix(origins, destinations);
            size_t n_orig = origins.size();
            size_t n_dest = destinations.size();
            py::array_t<double> result({n_orig, n_dest});
            auto buf = result.mutable_unchecked<2>();
            for (size_t i = 0; i < n_orig; ++i) {
                for (size_t j = 0; j < n_dest; ++j) {
                    buf(i, j) = flat[i * n_dest + j];
                }
            }
            return result;
        }, py::arg("origins"), py::arg("destinations"),
           "Compute distance matrix, returns numpy array (origins x destinations)");

    // Free functions
    m.def("build_ch", [](const ArrayGraph& g) {
        return build_ch(g);
    }, py::arg("graph"), "Build contraction hierarchy from graph",
       py::call_guard<py::gil_scoped_release>());

    m.def("route", [](const CHQuery& q, NodeID src, NodeID tgt) {
        return q.route(src, tgt);
    }, py::arg("ch_query"), py::arg("source"), py::arg("target"));

    m.def("validate", [](const ArrayGraph& graph, const CHQuery& query,
                          const std::string& mode, uint32_t pairs) {
        ValidationConfig cfg;
        cfg.mode = (mode == "exhaustive") ? ValidationConfig::EXHAUSTIVE
                                          : ValidationConfig::SAMPLED;
        cfg.sample_count = pairs;
        return validate_ch(graph, query, cfg);
    }, py::arg("graph"), py::arg("ch_query"),
       py::arg("mode") = "sampled", py::arg("pairs") = 10000);

    // Synthetic graph generators (wrap unique_ptr -> shared_ptr)
    m.def("make_grid_graph", [](uint32_t rows, uint32_t cols) -> std::shared_ptr<ArrayGraph> {
        return make_grid_graph(rows, cols);
    }, py::arg("rows"), py::arg("cols"));
    m.def("make_random_graph", [](uint32_t n, uint32_t m, Weight min_w, Weight max_w, uint64_t seed) -> std::shared_ptr<ArrayGraph> {
        return make_random_graph(n, m, min_w, max_w, seed);
    }, py::arg("n"), py::arg("m"),
       py::arg("min_w") = 1.0, py::arg("max_w") = 100.0,
       py::arg("seed") = 42);
    m.def("make_tree_with_bridges", [](uint32_t n, uint32_t extra_edges, uint64_t seed) -> std::shared_ptr<ArrayGraph> {
        return make_tree_with_bridges(n, extra_edges, seed);
    }, py::arg("n"), py::arg("extra_edges"), py::arg("seed") = 42);

    // Reference Dijkstra
    m.def("dijkstra_pair", [](const ArrayGraph& g, NodeID src, NodeID tgt) {
        return dijkstra_pair(g, src, tgt);
    }, py::arg("graph"), py::arg("source"), py::arg("target"));

    // One-to-many single-source shortest paths (distances + shortest-path tree). The primitive
    // for whole-graph flow loading (e.g. the future SUE flow layer, docs/FLOW_LAYER.md) and any
    // one-origin-to-many-destinations query. Heap-based; O((V+E) log V).
    py::class_<DijkstraResult>(m, "DijkstraResult")
        .def_property_readonly("distances", [](const DijkstraResult& r) {
            return py::array_t<Weight>(r.distances.size(), r.distances.data());
        })
        .def_property_readonly("predecessors", [](const DijkstraResult& r) {
            return py::array_t<NodeID>(r.predecessors.size(), r.predecessors.data());
        });
    m.def("dijkstra", [](const ArrayGraph& g, NodeID src) {
        return dijkstra(g, src);
    }, py::arg("graph"), py::arg("source"),
       "One-to-many Dijkstra from source. Returns a DijkstraResult with per-node distances "
       "(INF if unreachable) and predecessors (shortest-path tree; INVALID_NODE at the source "
       "and at unreachable nodes), both indexed by node id.",
       py::call_guard<py::gil_scoped_release>());
    m.def("removal_distances", [](const ArrayGraph& g, NodeID source,
                                   const py::array_t<int64_t, py::array::c_style |
                                                                py::array::forcecast>& edge_group,
                                   const std::vector<NodeID>& targets) {
        if (edge_group.ndim() != 1)
            throw std::invalid_argument("edge_group must be one-dimensional");
        std::vector<uint32_t> groups(edge_group.size());
        const int64_t* given = edge_group.data();
        for (size_t i = 0; i < groups.size(); ++i) {
            if (given[i] >= static_cast<int64_t>(NO_GROUP))
                throw std::invalid_argument("edge_group numbers must be below 4294967295");
            groups[i] = given[i] < 0 ? NO_GROUP : static_cast<uint32_t>(given[i]);
        }
        RemovalDistances r;
        {
            py::gil_scoped_release release;
            r = removal_distances(g, source, groups, targets);
        }
        const auto n = static_cast<py::ssize_t>(r.group.size());
        return py::make_tuple(py::array_t<uint32_t>(n, r.group.data()),
                              py::array_t<uint32_t>(n, r.target.data()),
                              py::array_t<Weight>(n, r.distance.data()));
    }, py::arg("graph"), py::arg("source"), py::arg("edge_group"), py::arg("targets"),
       "Shortest distances from source to targets with each group of edges removed, one group at a "
       "time. edge_group has one number per edge in Graph.to_coo() order; edges with a negative number "
       "are never removed. Returns (group, target index, distance) arrays with an entry for every "
       "target whose shortest path used the group; every other distance is unchanged. The distance is "
       "INF if the target is cut off.");
    m.def("reconstruct_path", [](const DijkstraResult& r, NodeID src, NodeID tgt) {
        return reconstruct_path(r, src, tgt);
    }, py::arg("result"), py::arg("source"), py::arg("target"),
       "Reconstruct the node path source->target from a DijkstraResult; empty if unreachable.");

    // --- Fragility types ---

    py::class_<EdgeFragility>(m, "EdgeFragility")
        .def_readonly("source", &EdgeFragility::source)
        .def_readonly("target", &EdgeFragility::target)
        .def_readonly("replacement_distance", &EdgeFragility::replacement_distance)
        .def_readonly("fragility_ratio", &EdgeFragility::fragility_ratio)
        .def("__repr__", [](const EdgeFragility& ef) {
            return "EdgeFragility(edge=(" + std::to_string(ef.source) + ","
                   + std::to_string(ef.target) + "), ratio="
                   + (std::isinf(ef.fragility_ratio) ? "inf" : std::to_string(ef.fragility_ratio)) + ")";
        });

    py::class_<FragilityResult>(m, "FragilityResult")
        .def_readonly("primary_distance", &FragilityResult::primary_distance)
        .def_readonly("primary_path", &FragilityResult::primary_path)
        .def_readonly("edge_fragilities", &FragilityResult::edge_fragilities)
        .def("valid", &FragilityResult::valid)
        .def("bottleneck_index", &FragilityResult::bottleneck_index)
        .def("bottleneck", &FragilityResult::bottleneck, py::return_value_policy::reference_internal)
        .def("__repr__", [](const FragilityResult& r) {
            if (!r.valid()) return std::string("FragilityResult(no path)");
            return "FragilityResult(distance=" + std::to_string(r.primary_distance)
                   + ", path_len=" + std::to_string(r.primary_path.size())
                   + ", edges=" + std::to_string(r.edge_fragilities.size()) + ")";
        });

    py::class_<AlternateRouteResult>(m, "AlternateRouteResult")
        .def_readonly("distance", &AlternateRouteResult::distance)
        .def_readonly("path", &AlternateRouteResult::path)
        .def_readonly("sharing", &AlternateRouteResult::sharing)
        .def_readonly("stretch", &AlternateRouteResult::stretch)
        .def("__repr__", [](const AlternateRouteResult& a) {
            return "AlternateRouteResult(distance=" + std::to_string(a.distance)
                   + ", stretch=" + std::to_string(a.stretch)
                   + ", sharing=" + std::to_string(a.sharing) + ")";
        });

    // ShortcutIndex
    py::class_<ShortcutIndex>(m, "ShortcutIndex")
        .def(py::init<const ContractionResult&>(), py::arg("ch"),
             py::keep_alive<1, 2>())
        .def("size", &ShortcutIndex::size)
        .def("__repr__", [](const ShortcutIndex& idx) {
            return "ShortcutIndex(original_edges=" + std::to_string(idx.size()) + ")";
        });

    // ViaPathConfig
    py::class_<ViaPathConfig>(m, "ViaPathConfig")
        .def(py::init<>())
        .def_readwrite("max_stretch", &ViaPathConfig::max_stretch)
        .def_readwrite("max_sharing", &ViaPathConfig::max_sharing)
        .def_readwrite("max_alternatives", &ViaPathConfig::max_alternatives);

    // BernsteinConfig
    py::class_<BernsteinConfig>(m, "BernsteinConfig")
        .def(py::init<>())
        .def_readwrite("epsilon", &BernsteinConfig::epsilon);

    // FragilityValidationReport
    py::class_<FragilityValidationReport>(m, "FragilityValidationReport")
        .def_readonly("passed", &FragilityValidationReport::passed)
        .def_readonly("pairs_tested", &FragilityValidationReport::pairs_tested)
        .def_readonly("edges_tested", &FragilityValidationReport::edges_tested)
        .def_readonly("mismatches", &FragilityValidationReport::mismatches)
        .def_readonly("max_absolute_error", &FragilityValidationReport::max_absolute_error)
        .def("__repr__", [](const FragilityValidationReport& r) {
            return "FragilityValidationReport(passed=" + std::string(r.passed ? "True" : "False")
                   + ", pairs=" + std::to_string(r.pairs_tested)
                   + ", edges=" + std::to_string(r.edges_tested)
                   + ", mismatches=" + std::to_string(r.mismatches) + ")";
        });

    // --- Fragility functions ---

    m.def("route_fragility", [](const ContractionResult& ch, const ShortcutIndex& idx,
                                 const ArrayGraph& graph, NodeID source, NodeID target) {
        return route_fragility(ch, idx, graph, source, target);
    }, py::arg("ch"), py::arg("shortcut_index"), py::arg("graph"),
       py::arg("source"), py::arg("target"),
       "Compute edge fragility for every edge on the shortest s-t path",
       py::call_guard<py::gil_scoped_release>());

    // --- edge_fragility: whole-graph per-edge fragility (path inflation + stranded cut size) ---
    py::class_<EdgeFragilityConfig>(m, "EdgeFragilityConfig")
        .def(py::init<>())
        .def_readwrite("compute_ratio", &EdgeFragilityConfig::compute_ratio)
        .def_readwrite("compute_stranded", &EdgeFragilityConfig::compute_stranded);

    py::class_<EdgeFragilityResult>(m, "EdgeFragilityResult")
        .def_property_readonly("fragility_ratio", [](const EdgeFragilityResult& r) {
            return py::array_t<double>(r.fragility_ratio.size(), r.fragility_ratio.data());
        })
        .def_property_readonly("replacement_distance", [](const EdgeFragilityResult& r) {
            return py::array_t<double>(r.replacement_distance.size(), r.replacement_distance.data());
        })
        .def_property_readonly("stranded_count", [](const EdgeFragilityResult& r) {
            return py::array_t<uint32_t>(r.stranded_count.size(), r.stranded_count.data());
        })
        .def_property_readonly("is_bridge", [](const EdgeFragilityResult& r) {
            return py::array_t<uint8_t>(r.is_bridge.size(), r.is_bridge.data());
        });

    m.def("edge_fragility", [](const ContractionResult& ch, const ShortcutIndex& idx,
                                const ArrayGraph& graph, EdgeFragilityConfig config) {
        return edge_fragility(ch, idx, graph, config);
    }, py::arg("ch"), py::arg("shortcut_index"), py::arg("graph"),
       py::arg("config") = EdgeFragilityConfig{},
       "What closing each road does to the network, one entry per edge in Graph.to_coo() order. All "
       "edges between the same two nodes close together. "
       "fragility_ratio is how many times longer the way around is, INF if there is none. "
       "stranded_count is then how many nodes are separated from the rest: the smaller side of the "
       "split, so a road to a single dead end scores 1 whatever is there. Every node counts the same. "
       "To rank roads by the people who lose a service, use gravel.services.rank_roads.",
       py::call_guard<py::gil_scoped_release>());

    m.def("batch_fragility", [](const ContractionResult& ch, const ShortcutIndex& idx,
                                 const ArrayGraph& graph,
                                 const std::vector<std::pair<NodeID, NodeID>>& pairs) {
        return batch_fragility(ch, idx, graph, pairs);
    }, py::arg("ch"), py::arg("shortcut_index"), py::arg("graph"), py::arg("pairs"),
       "Batch fragility for multiple O-D pairs (parallelized with OpenMP)",
       py::call_guard<py::gil_scoped_release>());

    m.def("find_alternative_routes", [](const ContractionResult& ch, NodeID source, NodeID target,
                                         const ViaPathConfig& config) {
        return find_alternative_routes(ch, source, target, config);
    }, py::arg("ch"), py::arg("source"), py::arg("target"),
       py::arg("config") = ViaPathConfig{},
       "Find alternative routes via the via-path method (Abraham et al.)");

    m.def("hershberger_suri", [](const ArrayGraph& graph, NodeID source, NodeID target) {
        return hershberger_suri(graph, source, target);
    }, py::arg("graph"), py::arg("source"), py::arg("target"),
       "Exact replacement paths via Hershberger-Suri SPT sensitivity analysis");

    m.def("bernstein_approx", [](const ArrayGraph& graph, NodeID source, NodeID target,
                                   const BernsteinConfig& config) {
        return bernstein_approx(graph, source, target, config);
    }, py::arg("graph"), py::arg("source"), py::arg("target"),
       py::arg("config") = BernsteinConfig{},
       "(1+epsilon)-approximate replacement paths via Bernstein's method");

    m.def("validate_fragility", [](const ContractionResult& ch, const ShortcutIndex& idx,
                                    const ArrayGraph& graph, uint32_t sample_count, double tolerance) {
        FragilityValidationConfig cfg;
        cfg.sample_count = sample_count;
        cfg.tolerance = tolerance;
        return validate_fragility(ch, idx, graph, cfg);
    }, py::arg("ch"), py::arg("shortcut_index"), py::arg("graph"),
       py::arg("sample_count") = 100, py::arg("tolerance") = 1e-6,
       "Validate route_fragility against naive leave-one-out Dijkstra");

    m.def("validate_shortcut_interaction", [](const ContractionResult& ch, const ShortcutIndex& idx,
                                               const ArrayGraph& graph, uint32_t sample_count, double tolerance) {
        FragilityValidationConfig cfg;
        cfg.sample_count = sample_count;
        cfg.tolerance = tolerance;
        return validate_shortcut_interaction(ch, idx, graph, cfg);
    }, py::arg("ch"), py::arg("shortcut_index"), py::arg("graph"),
       py::arg("sample_count") = 100, py::arg("tolerance") = 1e-6,
       "Validate blocked CH query against reference Dijkstra on uncontracted graph");

    // --- Network-level analysis ---

    // Polygon / SubgraphResult
    py::class_<Polygon>(m, "Polygon")
        .def(py::init<>())
        .def_readwrite("vertices", &Polygon::vertices);

    py::class_<Coord>(m, "Coord")
        .def(py::init<>())
        .def(py::init<double, double>())
        .def_readwrite("lat", &Coord::lat)
        .def_readwrite("lon", &Coord::lon);

    py::class_<SubgraphResult>(m, "SubgraphResult")
        .def_readonly("graph", &SubgraphResult::graph)
        .def_readonly("new_to_original", &SubgraphResult::new_to_original)
        .def_readonly("original_to_new", &SubgraphResult::original_to_new);

    m.def("extract_subgraph", &extract_subgraph,
          py::arg("graph"), py::arg("boundary"),
          "Extract subgraph within polygon boundary");

    // Algebraic connectivity
    m.def("algebraic_connectivity", &algebraic_connectivity,
          py::arg("graph"), "Compute Fiedler value (second smallest eigenvalue of Laplacian)",
          py::call_guard<py::gil_scoped_release>());

    // Edge betweenness
    py::class_<BetweennessConfig>(m, "BetweennessConfig")
        .def(py::init<>())
        .def_readwrite("sample_sources", &BetweennessConfig::sample_sources)
        .def_readwrite("range_limit", &BetweennessConfig::range_limit)
        .def_readwrite("seed", &BetweennessConfig::seed)
        .def_readwrite("deterministic", &BetweennessConfig::deterministic)
        .def_readwrite("edge_capacity", &BetweennessConfig::edge_capacity,
                       "Optional per-edge capacity (CSR order); when set, the result's "
                       "`criticality` = betweenness / capacity is populated.");

    py::class_<BetweennessResult>(m, "BetweennessResult")
        .def_readonly("edge_scores", &BetweennessResult::edge_scores)
        .def_readonly("node_scores", &BetweennessResult::node_scores)
        .def_readonly("sources_used", &BetweennessResult::sources_used)
        .def_readonly("criticality", &BetweennessResult::criticality,
                      "Capacity-normalized betweenness (load/capacity); empty unless "
                      "BetweennessConfig.edge_capacity was supplied.");

    m.def("edge_betweenness", &edge_betweenness,
          py::arg("graph"), py::arg("config") = BetweennessConfig{},
          "Compute edge betweenness centrality via Brandes' algorithm",
          py::call_guard<py::gil_scoped_release>());

    py::class_<NetworkDisruption>(m, "NetworkDisruption")
        .def_readonly("severed_fraction", &NetworkDisruption::severed_fraction)
        .def_property_readonly("stranded_round", [](const NetworkDisruption& d) {
            return py::array_t<double>(static_cast<py::ssize_t>(d.stranded_round.size()),
                                       d.stranded_round.data());
        });
    m.def("network_disruption",
          [](const ArrayGraph& graph, py::array_t<double, py::array::c_style | py::array::forcecast>
                 failure_round) {
              std::vector<double> fr(failure_round.data(),
                                     failure_round.data() + failure_round.size());
              return network_disruption(graph, fr);
          },
          py::arg("graph"), py::arg("failure_round"),
          "Per-stage connectivity-loss curve + per-edge stranded round from a per-edge "
          "failure_round array (CSR order; NaN = never removed).");

    m.def("edge_failure_round",
          [](const ArrayGraph& graph,
             const std::vector<std::pair<NodeID, NodeID>>& removal_sequence) {
              std::vector<double> out = edge_failure_round(graph, removal_sequence);
              return py::array_t<double>(static_cast<py::ssize_t>(out.size()), out.data());
          },
          py::arg("graph"), py::arg("removal_sequence"),
          "Per-edge removal stage (CSR order; NaN = survived) from a greedy removal_sequence.");

    m.def("failure_sequence_from_probabilities",
          [](py::array_t<double, py::array::c_style | py::array::forcecast> probs, int limit,
             int stages, std::uint64_t seed, bool exposure_order) {
              std::vector<double> p(probs.data(), probs.data() + probs.size());
              std::vector<double> out =
                  failure_sequence_from_probabilities(p, limit, stages, seed, exposure_order);
              return py::array_t<double>(static_cast<py::ssize_t>(out.size()), out.data());
          },
          py::arg("edge_probabilities"), py::arg("limit"), py::arg("stages"),
          py::arg("seed"), py::arg("exposure_order"),
          "Per-edge failure_round from per-edge probabilities (stochastic realization or "
          "exposure order; CSR edge order).");

    m.def("simplify_edge_geometry", &simplify_edge_geometry,
          py::arg("geometry"), py::arg("tolerance"),
          "Douglas-Peucker downscale of per-edge geometry (degrees; endpoints kept).");

    m.def("graph_from_endpoints",
          [](py::array_t<double, py::array::c_style | py::array::forcecast> src_xy,
             py::array_t<double, py::array::c_style | py::array::forcecast> tgt_xy,
             py::array_t<double, py::array::c_style | py::array::forcecast> weights,
             int precision, bool directed) {
              auto s = src_xy.unchecked<2>();
              auto t = tgt_xy.unchecked<2>();
              auto w = weights.unchecked<1>();
              const size_t e_count = static_cast<size_t>(s.shape(0));
              std::vector<Coord> src(e_count), tgt(e_count);
              std::vector<double> wv(e_count);
              for (size_t i = 0; i < e_count; ++i) {
                  src[i] = Coord{s(i, 0), s(i, 1)};
                  tgt[i] = Coord{t(i, 0), t(i, 1)};
                  wv[i] = w(i);
              }
              return graph_from_endpoints(src, tgt, wv, precision, directed);
          },
          py::arg("src_coords"), py::arg("tgt_coords"), py::arg("weights"),
          py::arg("precision"), py::arg("directed"),
          "Build a Graph from per-edge endpoint (lat, lon) arrays, snapping shared nodes.");

    m.def("capacity_weighted_importance", &capacity_weighted_importance,
          py::arg("betweenness"), py::arg("capacity"),
          "Capacity-weighted edge importance = betweenness x capacity (CSR edge order). "
          "Ranks high-throughput corridors above low-capacity streets of equal betweenness. "
          "Complements BetweennessResult.criticality (betweenness / capacity).");

    // Kirchhoff index
    py::class_<KirchhoffConfig>(m, "KirchhoffConfig")
        .def(py::init<>())
        .def_readwrite("num_probes", &KirchhoffConfig::num_probes)
        .def_readwrite("seed", &KirchhoffConfig::seed);

    m.def("kirchhoff_index", &kirchhoff_index,
          py::arg("graph"), py::arg("config") = KirchhoffConfig{},
          "Compute Kirchhoff index via stochastic trace estimation",
          py::call_guard<py::gil_scoped_release>());

    // Natural connectivity
    m.def("natural_connectivity", &natural_connectivity,
          py::arg("graph"), py::arg("num_probes") = 20,
          py::arg("lanczos_steps") = 50, py::arg("seed") = 42,
          "Compute natural connectivity via stochastic Lanczos quadrature",
          py::call_guard<py::gil_scoped_release>());

    // County fragility
    py::class_<CountyFragilityWeights>(m, "CountyFragilityWeights")
        .def(py::init<>())
        .def_readwrite("bridge_weight", &CountyFragilityWeights::bridge_weight)
        .def_readwrite("connectivity_weight", &CountyFragilityWeights::connectivity_weight)
        .def_readwrite("accessibility_weight", &CountyFragilityWeights::accessibility_weight)
        .def_readwrite("fragility_weight", &CountyFragilityWeights::fragility_weight);

    py::class_<CountyFragilityConfig>(m, "CountyFragilityConfig")
        .def(py::init<>())
        .def_readwrite("boundary", &CountyFragilityConfig::boundary)
        .def_property("betweenness_samples",
                      [](const CountyFragilityConfig& c) {
                          return static_cast<uint32_t>(c.betweenness_samples);
                      },
                      [](CountyFragilityConfig& c, uint32_t n) { c.betweenness_samples = n; },
                      "Source nodes sampled for the betweenness scores (default 100; 0 = exact). The "
                      "composite does not use them. progressive_fragility with GREEDY_BETWEENNESS "
                      "ranks roads by exact betweenness unless you assign a value here.")
        .def_readwrite("od_sample_count", &CountyFragilityConfig::od_sample_count)
        .def_readwrite("seed", &CountyFragilityConfig::seed)
        .def_readwrite("weights", &CountyFragilityConfig::weights)
        .def_readwrite("skip_spectral", &CountyFragilityConfig::skip_spectral,
                       "Skip algebraic connectivity and the Kirchhoff index (default False). Much "
                       "faster on large areas, but the composite then scores connectivity as worst "
                       "case (1.0), so compare it only with other runs that skip them.")
        .def_readwrite("node_weights", &CountyFragilityConfig::node_weights,
                       "Weight per node of the full graph (e.g. population): O-D pairs are sampled in "
                       "proportion to it. Empty (default) samples nodes uniformly.");

    py::class_<CountyFragilityResult>(m, "CountyFragilityResult")
        .def_readonly("composite_index", &CountyFragilityResult::composite_index)
        .def_readonly("bridges", &CountyFragilityResult::bridges)
        .def_readonly("betweenness", &CountyFragilityResult::betweenness)
        .def_readonly("algebraic_connectivity", &CountyFragilityResult::algebraic_connectivity)
        .def_readonly("kirchhoff_index_value", &CountyFragilityResult::kirchhoff_index_value)
        .def_readonly("sampled_fragilities", &CountyFragilityResult::sampled_fragilities)
        .def_readonly("no_detour_fraction", &CountyFragilityResult::no_detour_fraction,
                      "Share of sampled routes that one closure severs, dead-end access aside.")
        .def_readonly("dead_end_fraction", &CountyFragilityResult::dead_end_fraction,
                      "Share of sampled routes that start or end on a dead-end stretch.")
        .def_readonly("fragility_p25", &CountyFragilityResult::fragility_p25)
        .def_readonly("fragility_p50", &CountyFragilityResult::fragility_p50)
        .def_readonly("fragility_p75", &CountyFragilityResult::fragility_p75)
        .def_readonly("fragility_p90", &CountyFragilityResult::fragility_p90)
        .def_readonly("fragility_p99", &CountyFragilityResult::fragility_p99)
        .def_readonly("subgraph_nodes", &CountyFragilityResult::subgraph_nodes)
        .def_readonly("subgraph_edges", &CountyFragilityResult::subgraph_edges)
        .def_readonly("entry_point_count", &CountyFragilityResult::entry_point_count);

    m.def("county_fragility_index", [](const ArrayGraph& g, const ContractionResult& ch,
                                        const ShortcutIndex& idx, const CountyFragilityConfig& cfg) {
        return county_fragility_index(g, ch, idx, cfg);
    }, py::arg("graph"), py::arg("ch"), py::arg("shortcut_index"), py::arg("config"),
       "Compute county-level fragility index within polygon",
       py::call_guard<py::gil_scoped_release>());

    // AnalysisContext for cached analysis
    py::class_<AnalysisContextConfig>(m, "AnalysisContextConfig")
        .def(py::init<>())
        .def_readwrite("boundary", &AnalysisContextConfig::boundary)
        .def_readwrite("simplify", &AnalysisContextConfig::simplify);

    py::class_<AnalysisContext>(m, "AnalysisContext")
        .def("valid", &AnalysisContext::valid)
        .def_readonly("simplified", &AnalysisContext::simplified);

    m.def("build_analysis_context", &build_analysis_context,
          py::arg("graph"), py::arg("ch"), py::arg("shortcut_index"), py::arg("config"),
          "Build cached analysis context for repeated fragility computations",
          py::call_guard<py::gil_scoped_release>());

    m.def("county_fragility_with_context", [](const ArrayGraph& g, const ContractionResult& ch,
                                               const ShortcutIndex& idx, const CountyFragilityConfig& cfg,
                                               const AnalysisContext& ctx) {
        return county_fragility_index(g, ch, idx, cfg, &ctx);
    }, py::arg("graph"), py::arg("ch"), py::arg("shortcut_index"),
       py::arg("config"), py::arg("context"),
       "County fragility using pre-built analysis context",
          py::call_guard<py::gil_scoped_release>());

    // BridgeResult (already used in county fragility)
    py::class_<BridgeResult>(m, "BridgeResult")
        .def_readonly("bridges", &BridgeResult::bridges);

    // Per-edge bridge analysis (CH-free): is_bridge + stranded cut size per CSR edge.
    py::class_<EdgeBridgeInfo>(m, "EdgeBridgeInfo")
        .def_property_readonly("is_bridge", [](const EdgeBridgeInfo& r) {
            return py::array_t<uint8_t>(r.is_bridge.size(), r.is_bridge.data());
        })
        .def_property_readonly("cut_size", [](const EdgeBridgeInfo& r) {
            return py::array_t<uint32_t>(r.cut_size.size(), r.cut_size.data());
        });
    m.def("bridge_edge_info", [](const ArrayGraph& graph) { return bridge_edge_info(graph); },
          py::arg("graph"),
          "Per-edge bridge analysis in one Tarjan pass (no CH needed): for each CSR edge, "
          "whether it is a bridge and how many nodes it strands (the smaller side of its cut).",
          py::call_guard<py::gil_scoped_release>());

    // Landmarks
    py::class_<LandmarkData>(m, "LandmarkData")
        .def_readonly("num_landmarks", &LandmarkData::num_landmarks)
        .def("lower_bound", &LandmarkData::lower_bound,
             py::arg("source"), py::arg("target"));

    m.def("precompute_landmarks", &precompute_landmarks,
          py::arg("graph"), py::arg("num_landmarks") = 16, py::arg("seed") = 42,
          "Precompute landmark distances for ALT lower bounds");

    // Filtered fragility
    py::class_<FilterConfig>(m, "FilterConfig")
        .def(py::init<>())
        .def_readwrite("ch_level_percentile", &FilterConfig::ch_level_percentile)
        .def_readwrite("skip_ratio_threshold", &FilterConfig::skip_ratio_threshold)
        .def_readwrite("use_ch_level_filter", &FilterConfig::use_ch_level_filter)
        .def_readwrite("use_alt_filter", &FilterConfig::use_alt_filter);

    py::class_<FilteredFragilityResult, FragilityResult>(m, "FilteredFragilityResult")
        .def_readonly("edges_screened", &FilteredFragilityResult::edges_screened)
        .def_readonly("edges_computed", &FilteredFragilityResult::edges_computed);

    m.def("filtered_route_fragility", &filtered_route_fragility,
          py::arg("ch"), py::arg("shortcut_index"), py::arg("graph"),
          py::arg("landmarks"), py::arg("source"), py::arg("target"),
          py::arg("config") = FilterConfig{},
          "Route fragility with filter-then-verify pipeline");

    // O-D sampling
    py::class_<SamplingConfig>(m, "SamplingConfig")
        .def(py::init<>())
        .def_readwrite("total_samples", &SamplingConfig::total_samples)
        .def_readwrite("distance_strata", &SamplingConfig::distance_strata)
        .def_readwrite("long_distance_weight", &SamplingConfig::long_distance_weight)
        .def_readwrite("long_distance_threshold", &SamplingConfig::long_distance_threshold)
        .def_readwrite("seed", &SamplingConfig::seed)
        .def_readwrite("node_weights", &SamplingConfig::node_weights,
                       "Weight per node (e.g. population): origins and destinations are drawn in "
                       "proportion to it. Empty (default) samples nodes uniformly.");

    m.def("stratified_sample", &stratified_sample,
          py::arg("graph"), py::arg("ch"), py::arg("config") = SamplingConfig{},
          "Generate stratified O-D pairs for network-level fragility analysis");

    // CHBuildConfig — expose parallel flag
    py::class_<CHBuildConfig>(m, "CHBuildConfig")
        .def(py::init<>())
        .def_readwrite("parallel", &CHBuildConfig::parallel)
        .def_readwrite("batch_size", &CHBuildConfig::batch_size);

    m.def("build_ch_with_config", [](const ArrayGraph& g, const CHBuildConfig& config) {
        return build_ch(g, config);
    }, py::arg("graph"), py::arg("config"),
       "Build CH with custom configuration");

    // --- Location Fragility ---

    // SelectionStrategy must be registered before LocationFragilityConfig which uses it
    py::enum_<SelectionStrategy>(m, "SelectionStrategy")
        .value("GREEDY_FRAGILITY", SelectionStrategy::GREEDY_FRAGILITY)
        .value("GREEDY_BETWEENNESS", SelectionStrategy::GREEDY_BETWEENNESS)
        .value("MONTE_CARLO", SelectionStrategy::MONTE_CARLO);

    py::class_<IsolationWeights>(m, "IsolationWeights",
        "How much each part of the isolation risk counts. Only the proportions matter. Raises "
        "ValueError on use if a weight is negative or all are zero.")
        .def(py::init([](double disconnection, double distance_inflation, double coverage_gap) {
                 return IsolationWeights{disconnection, distance_inflation, coverage_gap};
             }),
             py::arg("disconnection") = 0.5, py::arg("distance_inflation") = 0.3,
             py::arg("coverage_gap") = 0.2)
        .def_readwrite("disconnection", &IsolationWeights::disconnection)
        .def_readwrite("distance_inflation", &IsolationWeights::distance_inflation)
        .def_readwrite("coverage_gap", &IsolationWeights::coverage_gap)
        .def("__repr__", [](const IsolationWeights& w) {
            return "IsolationWeights(disconnection=" + std::to_string(w.disconnection)
                   + ", distance_inflation=" + std::to_string(w.distance_inflation)
                   + ", coverage_gap=" + std::to_string(w.coverage_gap) + ")";
        });

    py::class_<LocationFragilityConfig>(m, "LocationFragilityConfig")
        .def(py::init<>())
        .def_readwrite("center", &LocationFragilityConfig::center)
        .def_readwrite("radius_meters", &LocationFragilityConfig::radius_meters)
        .def_readwrite("angular_bins", &LocationFragilityConfig::angular_bins)
        .def_readwrite("removal_fraction", &LocationFragilityConfig::removal_fraction)
        .def_readwrite("sample_count", &LocationFragilityConfig::sample_count)
        .def_readwrite("strategy", &LocationFragilityConfig::strategy)
        .def_readwrite("monte_carlo_runs", &LocationFragilityConfig::monte_carlo_runs)
        .def_readwrite("betweenness_samples", &LocationFragilityConfig::betweenness_samples)
        .def_readwrite("seed", &LocationFragilityConfig::seed)
        .def_readwrite("isolation_weights", &LocationFragilityConfig::isolation_weights,
                       "IsolationWeights: balance of disconnection, distance inflation and coverage gap.")
        .def_readwrite("node_weights", &LocationFragilityConfig::node_weights,
                       "Weight per node of the graph (e.g. population), so isolation is measured over "
                       "people rather than intersections. Empty (default) counts every node once.");

    py::class_<LocationKLevel>(m, "LocationKLevel")
        .def_readonly("k", &LocationKLevel::k)
        .def_readonly("mean_isolation_risk", &LocationKLevel::mean_isolation_risk)
        .def_readonly("std_isolation_risk", &LocationKLevel::std_isolation_risk)
        .def_readonly("p50", &LocationKLevel::p50)
        .def_readonly("p90", &LocationKLevel::p90)
        .def_readonly("mean_disconnected_frac", &LocationKLevel::mean_disconnected_frac)
        .def_readonly("mean_distance_inflation", &LocationKLevel::mean_distance_inflation)
        .def_readonly("run_values", &LocationKLevel::run_values);

    py::class_<LocationFragilityResult>(m, "LocationFragilityResult")
        .def_readonly("isolation_risk", &LocationFragilityResult::isolation_risk)
        .def_readonly("curve", &LocationFragilityResult::curve)
        .def_readonly("auc_normalized", &LocationFragilityResult::auc_normalized)
        .def_readonly("baseline_isolation_risk", &LocationFragilityResult::baseline_isolation_risk)
        .def_readonly("directional_coverage", &LocationFragilityResult::directional_coverage)
        .def_readonly("directional_fragility", &LocationFragilityResult::directional_fragility)
        .def_readonly("directional_asymmetry", &LocationFragilityResult::directional_asymmetry)
        .def_readonly("removal_sequence", &LocationFragilityResult::removal_sequence)
        .def_readonly("strategy_used", &LocationFragilityResult::strategy_used)
        .def_readonly("reachable_nodes", &LocationFragilityResult::reachable_nodes)
        .def_readonly("sp_edges_total", &LocationFragilityResult::sp_edges_total)
        .def_readonly("sp_edges_removed", &LocationFragilityResult::sp_edges_removed)
        .def_readonly("subgraph_nodes", &LocationFragilityResult::subgraph_nodes)
        .def_readonly("subgraph_edges", &LocationFragilityResult::subgraph_edges)
        .def("__repr__", [](const LocationFragilityResult& r) {
            return "LocationFragilityResult(isolation_risk=" + std::to_string(r.isolation_risk)
                   + ", reachable=" + std::to_string(r.reachable_nodes)
                   + ", sp_edges=" + std::to_string(r.sp_edges_total) + ")";
        });

    m.def("location_fragility", &location_fragility,
          py::arg("graph"), py::arg("ch"), py::arg("config"),
          "Compute isolation risk for a location using Dijkstra + incremental SSSP",
          py::call_guard<py::gil_scoped_release>());

    // --- Elevation + Closure Risk ---

    py::class_<ElevationData>(m, "ElevationData")
        .def_readonly("node_elevation", &ElevationData::node_elevation)
        .def("has_elevation", &ElevationData::has_elevation, py::arg("node"))
        .def("edge_max_elevation", &ElevationData::edge_max_elevation,
             py::arg("u"), py::arg("v"));

    m.def("elevation_from_array", &elevation_from_array, py::arg("elevations"),
          "Create ElevationData from a vector of per-node elevations");

    m.def("load_srtm_elevation", [](const ArrayGraph& graph, const FilePath& srtm_dir) {
              return load_srtm_elevation(graph, srtm_dir);
          },
          py::arg("graph"), py::arg("srtm_dir"),
          "Load SRTM HGT elevation data for graph nodes");

    m.def("save_elevation", [](const ElevationData& elevation, const FilePath& path) {
              save_elevation(elevation, path);
          }, py::arg("elevation"), py::arg("path"));
    m.def("load_elevation", [](const FilePath& path) { return load_elevation(path); },
          py::arg("path"));

    py::enum_<ClosureRiskTier>(m, "ClosureRiskTier")
        .value("LOW", ClosureRiskTier::LOW)
        .value("MODERATE", ClosureRiskTier::MODERATE)
        .value("HIGH", ClosureRiskTier::HIGH)
        .value("SEVERE", ClosureRiskTier::SEVERE);

    py::class_<ClosureRiskConfig>(m, "ClosureRiskConfig")
        .def(py::init<>())
        .def_readwrite("moderate_elevation", &ClosureRiskConfig::moderate_elevation)
        .def_readwrite("high_elevation", &ClosureRiskConfig::high_elevation)
        .def_readwrite("severe_elevation", &ClosureRiskConfig::severe_elevation)
        .def_static("defaults", &ClosureRiskConfig::defaults);

    py::class_<ClosureRiskData>(m, "ClosureRiskData")
        .def_readonly("edge_tiers", &ClosureRiskData::edge_tiers)
        .def("tier_fraction", &ClosureRiskData::tier_fraction, py::arg("tier"));

    m.def("classify_closure_risk", &classify_closure_risk,
          py::arg("graph"), py::arg("elevation"),
          py::arg("edge_labels") = std::vector<std::string>{},
          py::arg("config") = ClosureRiskConfig::defaults(),
          "Classify closure risk tier for every edge");

    m.def("seasonal_weight_multipliers", &seasonal_weight_multipliers,
          py::arg("risk"),
          py::arg("tier1_multiplier") = 1.0,
          py::arg("tier2_multiplier") = 1.5,
          py::arg("tier3_multiplier") = 3.0,
          "Compute seasonal weight multipliers from closure risk tiers");

    // --- Snapping ---

    py::class_<SnapResult>(m, "SnapResult", "Where a point landed on the network.")
        .def_readonly("edge_source", &SnapResult::edge_source)
        .def_readonly("edge_target", &SnapResult::edge_target)
        .def_readonly("t", &SnapResult::t, "Position along the edge: 0 at source, 1 at target.")
        .def_readonly("snapped_coord", &SnapResult::snapped_coord)
        .def_readonly("dist_to_source", &SnapResult::dist_to_source)
        .def_readonly("dist_to_target", &SnapResult::dist_to_target)
        .def_readonly("snap_distance_m", &SnapResult::snap_distance_m)
        .def_readonly("is_exact_node", &SnapResult::is_exact_node)
        .def_readonly("edge_weight", &SnapResult::edge_weight)
        .def("valid", &SnapResult::valid, "False if no edge was within max_distance_m.")
        .def("__repr__", [](const SnapResult& r) {
            if (!r.valid()) return std::string("SnapResult(no edge in range)");
            return "SnapResult(edge=" + std::to_string(r.edge_source) + "->"
                   + std::to_string(r.edge_target) + ", t=" + std::to_string(r.t)
                   + ", snap_distance_m=" + std::to_string(r.snap_distance_m) + ")";
        });

    py::class_<Snapper>(m, "Snapper", "Snaps coordinates to the nearest edge of a graph.")
        .def(py::init<const ArrayGraph&>(), py::arg("graph"),
             py::keep_alive<1, 2>())  // stores the graph by reference
        .def("snap", &Snapper::snap, py::arg("point"), py::arg("max_distance_m") = 500.0,
             "Nearest edge to a Coord; check .valid(), which is False if none is in range.")
        .def("snap_batch", &Snapper::snap_batch, py::arg("points"),
             py::arg("max_distance_m") = 500.0, "Snap many Coords (parallel); same order as given.",
             py::call_guard<py::gil_scoped_release>());

    py::class_<SnapQualityReport>(m, "SnapQualityReport")
        .def_readonly("total", &SnapQualityReport::total)
        .def_readonly("succeeded", &SnapQualityReport::succeeded)
        .def_readonly("failed", &SnapQualityReport::failed)
        .def_readonly("exact_node", &SnapQualityReport::exact_node)
        .def_readonly("warned", &SnapQualityReport::warned)
        .def_readonly("p50_distance_m", &SnapQualityReport::p50_distance_m)
        .def_readonly("p90_distance_m", &SnapQualityReport::p90_distance_m)
        .def_readonly("p95_distance_m", &SnapQualityReport::p95_distance_m)
        .def_readonly("p99_distance_m", &SnapQualityReport::p99_distance_m)
        .def_readonly("max_distance_m", &SnapQualityReport::max_distance_m);

    m.def("snap_quality", &snap_quality,
          py::arg("results"), py::arg("warn_threshold_m") = 200.0,
          "Generate snap quality report from batch results");

    // --- Graph Simplification ---

    py::class_<DegradationReport::StageReport>(m, "StageReport")
        .def_readonly("stage_name", &DegradationReport::StageReport::stage_name)
        .def_readonly("nodes_before", &DegradationReport::StageReport::nodes_before)
        .def_readonly("nodes_after", &DegradationReport::StageReport::nodes_after)
        .def_readonly("edges_before", &DegradationReport::StageReport::edges_before)
        .def_readonly("edges_after", &DegradationReport::StageReport::edges_after);

    py::class_<DegradationReport>(m, "DegradationReport")
        .def_readonly("od_pairs_sampled", &DegradationReport::od_pairs_sampled)
        .def_readonly("max_stretch", &DegradationReport::max_stretch)
        .def_readonly("p99_stretch", &DegradationReport::p99_stretch)
        .def_readonly("p95_stretch", &DegradationReport::p95_stretch)
        .def_readonly("p90_stretch", &DegradationReport::p90_stretch)
        .def_readonly("median_stretch", &DegradationReport::median_stretch)
        .def_readonly("mean_stretch", &DegradationReport::mean_stretch)
        .def_readonly("pairs_connected_before", &DegradationReport::pairs_connected_before)
        .def_readonly("pairs_connected_after", &DegradationReport::pairs_connected_after)
        .def_readonly("pairs_disconnected", &DegradationReport::pairs_disconnected)
        .def_readonly("connectivity_ratio", &DegradationReport::connectivity_ratio)
        .def_readonly("original_bridges", &DegradationReport::original_bridges)
        .def_readonly("preserved_bridges", &DegradationReport::preserved_bridges)
        .def_readonly("all_bridges_preserved", &DegradationReport::all_bridges_preserved)
        .def_readonly("stages", &DegradationReport::stages);

    py::class_<EdgeGeometry>(m, "EdgeGeometry")
        .def_property_readonly("offsets", [](const EdgeGeometry& g) -> py::array_t<uint32_t> {
            py::array_t<uint32_t> arr(static_cast<py::ssize_t>(g.offsets.size()));
            auto a = arr.mutable_unchecked<1>();
            for (py::ssize_t i = 0; i < a.shape(0); ++i) a(i) = g.offsets[i];
            return arr;
        }, "Prefix-sum offsets into points; size edge_count+1 (empty when no geometry).")
        .def_property_readonly("points", [](const EdgeGeometry& g) -> py::array_t<double> {
            const auto npts = static_cast<py::ssize_t>(g.points.size());
            py::array_t<double> arr({npts, py::ssize_t{2}});
            auto a = arr.mutable_unchecked<2>();
            for (py::ssize_t i = 0; i < npts; ++i) { a(i, 0) = g.points[i].lat; a(i, 1) = g.points[i].lon; }
            return arr;
        }, "All polyline vertices as an (M, 2) array of [lat, lon].")
        .def_property_readonly("elevated", [](const EdgeGeometry& g) { return flags_to_numpy(g.elevated); },
            "One bool per point: True if the road from it to the next point is elevated (a road "
            "bridge). Empty unless SimplificationConfig.elevated_edges was set.")
        .def_property_readonly("edge_count", [](const EdgeGeometry& g) { return g.edge_count(); })
        .def_property_readonly("empty", [](const EdgeGeometry& g) { return g.empty(); })
        .def("__len__", [](const EdgeGeometry& g) { return g.edge_count(); })
        .def("polyline", [](const EdgeGeometry& g, uint32_t e) -> py::array_t<double> {
            if (e >= g.edge_count()) throw py::index_error("edge index out of range");
            auto span = g.points_for(e);
            const auto k = static_cast<py::ssize_t>(span.size());
            py::array_t<double> arr({k, py::ssize_t{2}});
            auto a = arr.mutable_unchecked<2>();
            for (py::ssize_t i = 0; i < k; ++i) { a(i, 0) = span[i].lat; a(i, 1) = span[i].lon; }
            return arr;
        }, py::arg("edge"), "Edge e's polyline as a (k, 2) array of [lat, lon].");

    py::class_<SimplificationConfig>(m, "SimplificationConfig")
        .def(py::init<>())
        .def_readwrite("contract_degree2", &SimplificationConfig::contract_degree2)
        .def_readwrite("ch_level_keep_fraction", &SimplificationConfig::ch_level_keep_fraction)
        .def_readwrite("preserve_bridges", &SimplificationConfig::preserve_bridges)
        .def_readwrite("estimate_degradation", &SimplificationConfig::estimate_degradation)
        .def_readwrite("degradation_samples", &SimplificationConfig::degradation_samples)
        .def_readwrite("seed", &SimplificationConfig::seed)
        .def_readwrite("emit_geometry", &SimplificationConfig::emit_geometry)
        .def_property("elevated_edges",
            [](const SimplificationConfig& c) { return flags_to_numpy(c.elevated_edges); },
            [](SimplificationConfig& c, const OptionalFlags& f) { c.elevated_edges = elevated_flags(f); },
            "Optional bool per edge of the original graph, True on road bridges (see "
            "datasets.osm.elevated_edges). Carried into edge_geometry.elevated. None clears it.");

    py::class_<SimplificationResult>(m, "SimplificationResult")
        .def_readonly("graph", &SimplificationResult::graph)
        .def_readonly("new_to_original", &SimplificationResult::new_to_original)
        .def_readonly("original_nodes", &SimplificationResult::original_nodes)
        .def_readonly("original_edges", &SimplificationResult::original_edges)
        .def_readonly("simplified_nodes", &SimplificationResult::simplified_nodes)
        .def_readonly("simplified_edges", &SimplificationResult::simplified_edges)
        .def_readonly("degradation", &SimplificationResult::degradation)
        .def_readonly("edge_geometry", &SimplificationResult::edge_geometry)
        .def("__repr__", [](const SimplificationResult& r) {
            return "SimplificationResult(nodes=" + std::to_string(r.original_nodes)
                   + " -> " + std::to_string(r.simplified_nodes)
                   + ", edges=" + std::to_string(r.original_edges)
                   + " -> " + std::to_string(r.simplified_edges) + ")";
        });

    m.def("simplify_graph", &simplify_graph,
          py::arg("graph"),
          py::arg("ch") = nullptr,
          py::arg("shortcut_index") = nullptr,
          py::arg("config") = SimplificationConfig{},
          "Simplify graph with configurable pruning and degradation estimation");

    py::enum_<ParallelWeightPolicy>(m, "ParallelWeightPolicy",
        "How to merge parallel-edge weights when condensing (MIN = fastest parallel, the default).")
        .value("MIN", ParallelWeightPolicy::MIN)
        .value("MAX", ParallelWeightPolicy::MAX)
        .value("MEAN", ParallelWeightPolicy::MEAN);

    m.def("condense_parallel_edges", &condense_parallel_edges,
          py::arg("graph"), py::arg("policy") = ParallelWeightPolicy::MIN,
          "Collapse parallel edges (same ordered node pair) into one, merging weights per policy. "
          "Opt-in: parallel edges are meaningful (redundancy) by default. Returns a new Graph.");

    m.def("carry_node_weights", &carry_node_weights,
          py::arg("original"), py::arg("new_to_original"), py::arg("node_weights"),
          "Move per-node weights (e.g. population) onto a simplified graph: each removed node's "
          "weight goes to the surviving node nearest to it, so the total is kept. Pass "
          "SimplificationResult.new_to_original; returns one weight per simplified node.");

    // Edge labels for category filtering
    py::class_<EdgeCategoryLabels>(m, "EdgeCategoryLabels")
        .def(py::init<>())
        .def_readwrite("categories", &EdgeCategoryLabels::categories)
        .def_static("from_strings", &EdgeCategoryLabels::from_strings,
                     py::arg("labels"), py::arg("rank_map"), py::arg("default_rank") = 255)
        .def_static("osm_road_ranks", &EdgeCategoryLabels::osm_road_ranks);

    m.def("make_category_filter", &make_category_filter,
          py::arg("labels"), py::arg("max_category"),
          "Edge filter for classify_bridges: keeps edges whose category is <= max_category.");

    // --- Bridge Classification ---

    py::enum_<BridgeType>(m, "BridgeType")
        .value("STRUCTURAL", BridgeType::STRUCTURAL)
        .value("FILTER_INDUCED", BridgeType::FILTER_INDUCED);

    py::class_<BridgeClassification>(m, "BridgeClassification")
        .def_readonly("bridges", &BridgeClassification::bridges)
        .def_readonly("types", &BridgeClassification::types)
        .def_readonly("structural_count", &BridgeClassification::structural_count)
        .def_readonly("filter_induced_count", &BridgeClassification::filter_induced_count);

    m.def("classify_bridges", &classify_bridges,
          py::arg("graph"), py::arg("edge_filter"),
          "Classify the bridges of a filtered graph as structural (also bridges in the full graph) or "
          "filter-induced. edge_filter(edge_index) -> bool says which edges to keep: use "
          "make_category_filter or any Python function.");

    // --- Scenario Fragility ---

    py::enum_<HazardRule>(m, "HazardRule",
        "When an edge counts as inside a hazard zone. INTERSECTS is a plan-view test: a bridge "
        "spanning a flood zone is flagged unless `elevated` flags say otherwise.")
        .value("BOTH_ENDPOINTS", HazardRule::BOTH_ENDPOINTS,
               "Both endpoints lie inside the zone; misses edges that cross it.")
        .value("INTERSECTS", HazardRule::INTERSECTS,
               "Any part of the edge touches the zone, even with no node inside (default).");

    py::class_<ScenarioConfig>(m, "ScenarioConfig")
        .def(py::init<>())
        .def_readwrite("baseline", &ScenarioConfig::baseline)
        .def_readwrite("blocked_edges", &ScenarioConfig::blocked_edges)
        .def_readwrite("hazard_footprint", &ScenarioConfig::hazard_footprint)
        .def_readwrite("hazard_rule", &ScenarioConfig::hazard_rule,
                       "Which edges hazard_footprint blocks (HazardRule; default INTERSECTS).")
        .def_readwrite("edge_geometry", &ScenarioConfig::edge_geometry,
                       "Optional EdgeGeometry (copied) used by HazardRule.INTERSECTS.")
        .def_property("elevated",
            [](const ScenarioConfig& c) { return flags_to_numpy(c.elevated); },
            [](ScenarioConfig& c, const OptionalFlags& f) { c.elevated = elevated_flags(f); },
            "Optional bool per edge, or per point of edge_geometry: roads hazard_footprint passes "
            "under and never blocks. None clears it.");

    py::class_<ScenarioResult>(m, "ScenarioResult")
        .def_readonly("baseline", &ScenarioResult::baseline)
        .def_readonly("scenario", &ScenarioResult::scenario)
        .def_readonly("delta_composite", &ScenarioResult::delta_composite)
        .def_readonly("relative_change", &ScenarioResult::relative_change)
        .def_readonly("edges_blocked", &ScenarioResult::edges_blocked)
        .def_readonly("bridges_blocked", &ScenarioResult::bridges_blocked);

    m.def("scenario_fragility", &scenario_fragility,
          py::arg("graph"), py::arg("ch"), py::arg("shortcut_index"), py::arg("config"),
          "Compare baseline vs scenario fragility with blocked edges",
          py::call_guard<py::gil_scoped_release>());

    m.def("edges_in_polygon",
          [](const ArrayGraph& graph, const Polygon& polygon, HazardRule rule,
             const EdgeGeometry* geometry, const OptionalFlags& elevated) {
              const auto flags = elevated_flags(elevated);
              py::gil_scoped_release release;
              return edges_in_polygon(graph, polygon, rule, geometry, flags);
          },
          py::arg("graph"), py::arg("polygon"),
          py::arg("rule") = HazardRule::INTERSECTS, py::arg("geometry") = nullptr,
          py::arg("elevated") = py::none(),
          "Graph edges inside a polygon as (u, v) pairs, for hazard footprint conversion. `rule` "
          "decides what counts as inside; `geometry` (an EdgeGeometry aligned with the graph) "
          "supplies real road shapes for HazardRule.INTERSECTS. `elevated` flags roads the hazard "
          "passes under (one bool per edge, or per point of `geometry`), which are never inside.");

    m.def("hazard_edge_probabilities",
          [](const ArrayGraph& graph, const std::vector<std::pair<Polygon, double>>& zones,
             double baseline, HazardRule rule, const EdgeGeometry* geometry,
             const OptionalFlags& elevated) {
              const auto flags = elevated_flags(elevated);
              std::vector<double> out;
              {
                  py::gil_scoped_release release;
                  out = hazard_edge_probabilities(graph, zones, baseline, rule, geometry, flags);
              }
              return py::array_t<double>(static_cast<py::ssize_t>(out.size()), out.data());
          },
          py::arg("graph"), py::arg("zones"), py::arg("baseline") = 0.0,
          py::arg("rule") = HazardRule::INTERSECTS, py::arg("geometry") = nullptr,
          py::arg("elevated") = py::none(),
          "Per-edge failure probability (CSR order) from (polygon, prob) zones; max wins where "
          "zones overlap. `rule`, `geometry` and `elevated` as in edges_in_polygon.");

    // --- Stochastic fragility (Monte Carlo over per-edge failure probabilities) ---
    py::enum_<StochasticTarget>(m, "StochasticTarget")
        .value("OD_DISTANCE_INFLATION", StochasticTarget::OD_DISTANCE_INFLATION)
        .value("LOCATION_ISOLATION", StochasticTarget::LOCATION_ISOLATION)
        .value("INTER_REGION", StochasticTarget::INTER_REGION);

    py::class_<StochasticFragilityConfig>(m, "StochasticFragilityConfig")
        .def(py::init<>())
        .def_readwrite("monte_carlo_runs", &StochasticFragilityConfig::monte_carlo_runs)
        .def_readwrite("seed", &StochasticFragilityConfig::seed)
        .def_readwrite("target", &StochasticFragilityConfig::target)
        .def_readwrite("od_sample_count", &StochasticFragilityConfig::od_sample_count)
        .def_readwrite("center", &StochasticFragilityConfig::center)
        .def_readwrite("od_pairs", &StochasticFragilityConfig::od_pairs)
        .def_readwrite("exceedance_thresholds",
                       &StochasticFragilityConfig::exceedance_thresholds)
        .def_readwrite("pair_directions", &StochasticFragilityConfig::pair_directions,
                       "Fail the two directions of a road together, with the larger of their "
                       "probabilities (default True). Off, every directed edge fails on its own. "
                       "Parallel roads stay independent; one-way roads are unaffected.");

    py::class_<StochasticFragilityResult>(m, "StochasticFragilityResult")
        .def_readonly("mean", &StochasticFragilityResult::mean)
        .def_readonly("std_dev", &StochasticFragilityResult::std_dev)
        .def_readonly("p50", &StochasticFragilityResult::p50)
        .def_readonly("p90", &StochasticFragilityResult::p90)
        .def_readonly("p99", &StochasticFragilityResult::p99)
        .def_readonly("mean_disconnected_fraction",
                      &StochasticFragilityResult::mean_disconnected_fraction)
        .def_readonly("severed_run_fraction", &StochasticFragilityResult::severed_run_fraction,
                      "Fraction of runs in which every probe pair was disconnected.")
        .def_readonly("exceedance", &StochasticFragilityResult::exceedance)
        .def_readonly("run_values", &StochasticFragilityResult::run_values)
        .def_readonly("run_disconnected", &StochasticFragilityResult::run_disconnected)
        .def_readonly("edge_failure_frequency", &StochasticFragilityResult::edge_failure_frequency)
        .def_readonly("runs", &StochasticFragilityResult::runs)
        .def_readonly("probe_pairs", &StochasticFragilityResult::probe_pairs);

    m.def("stochastic_fragility", &stochastic_fragility,
          py::arg("graph"), py::arg("ch"), py::arg("shortcut_index"),
          py::arg("edge_probabilities"),
          py::arg("config") = StochasticFragilityConfig{},
          "Distribution of fragility under per-edge failures "
          "(edge fails w.p. edge_probabilities[e]; the two directions of a road fail together "
          "unless config.pair_directions is off). Monte Carlo over realizations; "
          "measures distance inflation + disconnection across probe O-D pairs. "
          "Feed floodplain / hazard-derived probabilities in as the array.",
          py::call_guard<py::gil_scoped_release>());

    py::class_<FailureSampler>(m, "FailureSampler",
        "Draws which roads fail, given a failure probability per edge.\n\n"
        "Build it once per graph and probability array, then call draw(seed) once per run. Run r "
        "of stochastic_fragility (from 0) is draw(config.seed + r + 1).")
        .def(py::init([](const ArrayGraph& graph,
                         py::array_t<double, py::array::c_style | py::array::forcecast> probs,
                         bool pair_directions) {
                 if (probs.ndim() != 1)
                     throw py::value_error("edge_probabilities must be a 1-D array");
                 std::vector<double> p(probs.data(), probs.data() + probs.size());
                 py::gil_scoped_release release;
                 return FailureSampler(graph, std::move(p), pair_directions);
             }),
             py::arg("graph"), py::arg("edge_probabilities"), py::arg("pair_directions") = true)
        .def("draw", [](const FailureSampler& s, uint64_t seed) {
                 std::vector<EdgeID> failed;
                 {
                     py::gil_scoped_release release;
                     s.draw(seed, failed);
                 }
                 py::array_t<bool> out(static_cast<py::ssize_t>(s.edge_count()));
                 std::fill_n(out.mutable_data(), s.edge_count(), false);
                 for (EdgeID e : failed) out.mutable_data()[e] = true;
                 return out;
             }, py::arg("seed"),
             "One bool per edge (CSR order): True where the edge fails. The same seed always gives "
             "the same edges.")
        .def_property_readonly("twins", [](const FailureSampler& s) {
                 const auto& twins = s.twins();
                 py::array_t<int64_t> out(static_cast<py::ssize_t>(twins.size()));
                 std::transform(twins.begin(), twins.end(), out.mutable_data(), [](EdgeID t) {
                     return t == FailureSampler::NO_TWIN ? int64_t{-1} : static_cast<int64_t>(t);
                 });
                 return out;
             },
             "Per edge, the index of the reverse edge of the same road, or -1 for a one-way road. "
             "Empty when pair_directions is off.")
        .def_property_readonly("edge_count", &FailureSampler::edge_count);

    // --- Cascading failure (Motter-Lai, experimental topological stress test) ---
    py::class_<CascadeFragilityConfig>(m, "CascadeFragilityConfig")
        .def(py::init<>())
        .def_readwrite("alpha", &CascadeFragilityConfig::alpha)
        .def_readwrite("trigger_edges", &CascadeFragilityConfig::trigger_edges)
        .def_readwrite("betweenness_config", &CascadeFragilityConfig::betweenness_config)
        .def_readwrite("max_iterations", &CascadeFragilityConfig::max_iterations);

    py::class_<CascadeFragilityResult>(m, "CascadeFragilityResult")
        .def_readonly("cascade_size", &CascadeFragilityResult::cascade_size)
        .def_readonly("cascade_fraction", &CascadeFragilityResult::cascade_fraction)
        .def_readonly("largest_component_fraction",
                      &CascadeFragilityResult::largest_component_fraction)
        .def_readonly("iterations", &CascadeFragilityResult::iterations)
        .def_readonly("trigger_size", &CascadeFragilityResult::trigger_size)
        .def_readonly("failed_edges", &CascadeFragilityResult::failed_edges);

    py::class_<CascadeAlphaPoint>(m, "CascadeAlphaPoint")
        .def_readonly("alpha", &CascadeAlphaPoint::alpha)
        .def_readonly("cascade_fraction", &CascadeAlphaPoint::cascade_fraction)
        .def_readonly("iterations", &CascadeAlphaPoint::iterations);

    m.def("cascade_fragility", &cascade_fragility,
          py::arg("graph"), py::arg("config") = CascadeFragilityConfig{},
          "Motter-Lai cascading edge failure (experimental, topological). Load = betweenness, "
          "capacity = (1+alpha)*initial_load; iterate to a fixed point. Reports cascade "
          "fraction and largest_component_fraction. NOT a physical/flow model (see DD-6).",
          py::call_guard<py::gil_scoped_release>());

    m.def("cascade_vs_alpha", &cascade_vs_alpha,
          py::arg("graph"), py::arg("config"), py::arg("alphas"),
          "Sweep alpha: cascade fraction + iteration count per tolerance value.",
          py::call_guard<py::gil_scoped_release>());

    // --- Uncertainty Quantification ---

    py::class_<EnsembleConfig>(m, "EnsembleConfig")
        .def(py::init<>())
        .def_readwrite("base_config", &EnsembleConfig::base_config)
        .def_readwrite("num_runs", &EnsembleConfig::num_runs)
        .def_readwrite("base_seed", &EnsembleConfig::base_seed);

    py::class_<UncertaintyResult>(m, "UncertaintyResult")
        .def_readonly("ensemble", &UncertaintyResult::ensemble)
        .def_readonly("mean_composite", &UncertaintyResult::mean_composite)
        .def_readonly("std_composite", &UncertaintyResult::std_composite)
        .def_readonly("min_composite", &UncertaintyResult::min_composite)
        .def_readonly("max_composite", &UncertaintyResult::max_composite)
        .def_readonly("composite_p25", &UncertaintyResult::composite_p25)
        .def_readonly("composite_p50", &UncertaintyResult::composite_p50)
        .def_readonly("composite_p75", &UncertaintyResult::composite_p75)
        .def_readonly("coefficient_of_variation", &UncertaintyResult::coefficient_of_variation);

    m.def("ensemble_fragility", &ensemble_fragility,
          py::arg("graph"), py::arg("ch"), py::arg("shortcut_index"), py::arg("config"),
          "Run county_fragility_index N times with different seeds for variance estimation",
          py::call_guard<py::gil_scoped_release>());

    py::class_<WeightSensitivityConfig>(m, "WeightSensitivityConfig")
        .def(py::init<>())
        .def_readwrite("base_config", &WeightSensitivityConfig::base_config)
        .def_readwrite("perturbation_range", &WeightSensitivityConfig::perturbation_range)
        .def_readwrite("grid_points", &WeightSensitivityConfig::grid_points);

    py::class_<WeightSensitivityResult>(m, "WeightSensitivityResult")
        .def_readonly("sensitivity_bridge", &WeightSensitivityResult::sensitivity_bridge)
        .def_readonly("sensitivity_connectivity", &WeightSensitivityResult::sensitivity_connectivity)
        .def_readonly("sensitivity_accessibility", &WeightSensitivityResult::sensitivity_accessibility)
        .def_readonly("sensitivity_fragility", &WeightSensitivityResult::sensitivity_fragility)
        .def_readonly("composite_min", &WeightSensitivityResult::composite_min)
        .def_readonly("composite_max", &WeightSensitivityResult::composite_max)
        .def_readonly("weight_grid", &WeightSensitivityResult::weight_grid)
        .def_readonly("composite_values", &WeightSensitivityResult::composite_values);

    m.def("weight_sensitivity", &weight_sensitivity,
          py::arg("graph"), py::arg("ch"), py::arg("shortcut_index"), py::arg("config"),
          "One-at-a-time weight perturbation analysis for composite index stability",
          py::call_guard<py::gil_scoped_release>());

    // --- Edge Confidence ---

    py::class_<EdgeConfidence>(m, "EdgeConfidence")
        .def_readonly("scores", &EdgeConfidence::scores)
        .def("weight_multiplier", &EdgeConfidence::weight_multiplier, py::arg("edge_index"));

    m.def("estimate_osm_confidence", &estimate_osm_confidence,
          py::arg("graph"), py::arg("metadata"),
          "Estimate per-edge confidence from OSM metadata heuristics");

    m.def("confidence_from_array", &confidence_from_array,
          py::arg("values"), "Create EdgeConfidence from a flat array");

    // --- Tiled Fragility ---

    py::class_<TileConfig>(m, "TileConfig")
        .def(py::init<>())
        .def_readwrite("min_lat", &TileConfig::min_lat)
        .def_readwrite("max_lat", &TileConfig::max_lat)
        .def_readwrite("min_lon", &TileConfig::min_lon)
        .def_readwrite("max_lon", &TileConfig::max_lon)
        .def_readwrite("tile_size_meters", &TileConfig::tile_size_meters)
        .def_readwrite("location_config", &TileConfig::location_config);

    py::class_<TileResult>(m, "TileResult")
        .def_readonly("center", &TileResult::center)
        .def_readonly("fragility", &TileResult::fragility);

    py::class_<TiledFragilityResult>(m, "TiledFragilityResult")
        .def_readonly("tiles", &TiledFragilityResult::tiles)
        .def_readonly("rows", &TiledFragilityResult::rows)
        .def_readonly("cols", &TiledFragilityResult::cols)
        .def_readonly("mean_isolation_risk", &TiledFragilityResult::mean_isolation_risk)
        .def_readonly("max_isolation_risk", &TiledFragilityResult::max_isolation_risk)
        .def_readonly("min_isolation_risk", &TiledFragilityResult::min_isolation_risk)
        .def_readonly("max_risk_location", &TiledFragilityResult::max_risk_location);

    m.def("tiled_fragility_analysis", &tiled_fragility_analysis,
          py::arg("graph"), py::arg("ch"), py::arg("config"),
          "Run location_fragility across a spatial grid for fragility field mapping",
          py::call_guard<py::gil_scoped_release>());

    // --- Progressive Elimination Fragility ---

    py::enum_<RecomputeMode>(m, "RecomputeMode")
        .value("FULL_RECOMPUTE", RecomputeMode::FULL_RECOMPUTE)
        .value("FAST_APPROXIMATE", RecomputeMode::FAST_APPROXIMATE);

    py::class_<ProgressiveFragilityConfig>(m, "ProgressiveFragilityConfig")
        .def(py::init<>())
        .def_readwrite("base_config", &ProgressiveFragilityConfig::base_config)
        .def_readwrite("selection_strategy", &ProgressiveFragilityConfig::selection_strategy)
        .def_readwrite("k_max", &ProgressiveFragilityConfig::k_max)
        .def_readwrite("k_max_fraction", &ProgressiveFragilityConfig::k_max_fraction)
        .def_readwrite("monte_carlo_runs", &ProgressiveFragilityConfig::monte_carlo_runs)
        .def_readwrite("base_seed", &ProgressiveFragilityConfig::base_seed)
        .def_readwrite("recompute_mode", &ProgressiveFragilityConfig::recompute_mode)
        .def_readwrite("critical_k_threshold", &ProgressiveFragilityConfig::critical_k_threshold)
        .def_readwrite("jump_detection_delta", &ProgressiveFragilityConfig::jump_detection_delta);

    py::class_<KLevelResult>(m, "KLevelResult")
        .def_readonly("k", &KLevelResult::k)
        .def_readonly("mean_composite", &KLevelResult::mean_composite)
        .def_readonly("std_composite", &KLevelResult::std_composite)
        .def_readonly("p25", &KLevelResult::p25)
        .def_readonly("p50", &KLevelResult::p50)
        .def_readonly("p75", &KLevelResult::p75)
        .def_readonly("p90", &KLevelResult::p90)
        .def_readonly("iqr", &KLevelResult::iqr)
        .def_readonly("fraction_disconnected", &KLevelResult::fraction_disconnected)
        .def_readonly("run_values", &KLevelResult::run_values)
        .def_readonly("removed_edge", &KLevelResult::removed_edge);

    py::class_<ProgressiveFragilityResult>(m, "ProgressiveFragilityResult")
        .def_readonly("curve", &ProgressiveFragilityResult::curve)
        .def_readonly("auc_raw", &ProgressiveFragilityResult::auc_raw)
        .def_readonly("auc_normalized", &ProgressiveFragilityResult::auc_normalized)
        .def_readonly("auc_excess", &ProgressiveFragilityResult::auc_excess)
        .def_readonly("critical_k", &ProgressiveFragilityResult::critical_k)
        .def_readonly("jump_detected", &ProgressiveFragilityResult::jump_detected)
        .def_readonly("jump_at_k", &ProgressiveFragilityResult::jump_at_k)
        .def_readonly("jump_magnitude", &ProgressiveFragilityResult::jump_magnitude)
        .def_readonly("removal_sequence", &ProgressiveFragilityResult::removal_sequence)
        .def_readonly("strategy_used", &ProgressiveFragilityResult::strategy_used)
        .def_readonly("subgraph_nodes", &ProgressiveFragilityResult::subgraph_nodes)
        .def_readonly("subgraph_edges", &ProgressiveFragilityResult::subgraph_edges)
        .def_readonly("k_max_used", &ProgressiveFragilityResult::k_max_used);

    m.def("progressive_fragility", &progressive_fragility,
          py::arg("graph"), py::arg("ch"), py::arg("shortcut_index"), py::arg("config"),
          "Progressive elimination fragility: degradation curve under sequential edge removal",
          py::call_guard<py::gil_scoped_release>());

    // --- EdgeSampler ---

    py::enum_<SamplingStrategy>(m, "SamplingStrategy")
        .value("UNIFORM_RANDOM", SamplingStrategy::UNIFORM_RANDOM)
        .value("STRATIFIED_BY_CLASS", SamplingStrategy::STRATIFIED_BY_CLASS)
        .value("IMPORTANCE_WEIGHTED", SamplingStrategy::IMPORTANCE_WEIGHTED)
        .value("SPATIALLY_STRATIFIED", SamplingStrategy::SPATIALLY_STRATIFIED)
        .value("CLUSTER_DISPERSED", SamplingStrategy::CLUSTER_DISPERSED);

    py::class_<SamplerConfig>(m, "SamplerConfig")
        .def(py::init<>())
        .def_readwrite("strategy", &SamplerConfig::strategy)
        .def_readwrite("target_count", &SamplerConfig::target_count)
        .def_readwrite("weights", &SamplerConfig::weights)
        .def_readwrite("proportional", &SamplerConfig::proportional)
        .def_readwrite("grid_rows", &SamplerConfig::grid_rows)
        .def_readwrite("grid_cols", &SamplerConfig::grid_cols)
        .def_readwrite("min_spacing_m", &SamplerConfig::min_spacing_m)
        .def_readwrite("seed", &SamplerConfig::seed);

    py::class_<EdgeSampler>(m, "EdgeSampler")
        .def(py::init<const ArrayGraph&>(), py::arg("graph"),
             py::keep_alive<1, 2>())  // EdgeSampler stores a Graph& — keep it alive
        .def("sample", &EdgeSampler::sample, py::arg("config"))
        .def("sample_pairs", &EdgeSampler::sample_pairs, py::arg("config"));

    // --- RegionAssignment ---

    py::class_<AssignmentConfig>(m, "AssignmentConfig")
        .def(py::init<>())
        .def_readwrite("seed", &AssignmentConfig::seed);

    py::class_<RegionSpec>(m, "RegionSpec")
        .def(py::init<>())
        .def_readwrite("region_id", &RegionSpec::region_id)
        .def_readwrite("label", &RegionSpec::label)
        .def_readwrite("boundary", &RegionSpec::boundary);

    py::class_<RegionAssignment>(m, "RegionAssignment")
        .def_readonly("region_index", &RegionAssignment::region_index)
        .def_readonly("regions", &RegionAssignment::regions)
        .def_readonly("region_node_counts", &RegionAssignment::region_node_counts)
        .def_readonly("unassigned_count", &RegionAssignment::unassigned_count)
        .def("region_id_of", &RegionAssignment::region_id_of, py::arg("node"));

    py::class_<GeoJSONLoadConfig>(m, "GeoJSONLoadConfig")
        .def(py::init<>())
        .def_readwrite("region_id_property", &GeoJSONLoadConfig::region_id_property)
        .def_readwrite("label_property", &GeoJSONLoadConfig::label_property);

    m.def("assign_nodes_to_regions", &assign_nodes_to_regions,
          py::arg("graph"), py::arg("regions"), py::arg("config") = AssignmentConfig{},
          "Assign graph nodes to geographic boundary regions");

    m.def("load_regions_geojson", [](const FilePath& path, const GeoJSONLoadConfig& config) {
              return load_regions_geojson(path, config);
          },
          py::arg("geojson_path"), py::arg("config") = GeoJSONLoadConfig{},
          "Load boundary regions from a GeoJSON file");

    m.def("boundary_nodes", &boundary_nodes,
          py::arg("graph"), py::arg("assignment"),
          "Find nodes at region boundaries");

    // --- TIGER loaders ---

    m.def("load_tiger_counties",
          [](const FilePath& path) { return load_tiger_counties(path); }, py::arg("geojson_path"),
          "Load TIGER county boundaries (GEOID/NAMELSAD)");
    m.def("load_tiger_states",
          [](const FilePath& path) { return load_tiger_states(path); }, py::arg("geojson_path"),
          "Load TIGER state boundaries (STATEFP/NAME)");
    m.def("load_tiger_cbsas",
          [](const FilePath& path) { return load_tiger_cbsas(path); }, py::arg("geojson_path"),
          "Load TIGER CBSA boundaries (CBSAFP/NAME)");
    m.def("load_tiger_places",
          [](const FilePath& path) { return load_tiger_places(path); }, py::arg("geojson_path"),
          "Load TIGER place boundaries (GEOID/NAMELSAD)");
    m.def("load_tiger_urban_areas",
          [](const FilePath& path) { return load_tiger_urban_areas(path); }, py::arg("geojson_path"),
          "Load TIGER urban area boundaries (UACE10/NAME10)");

    // --- Border Edges ---

    py::class_<RegionPair>(m, "RegionPair")
        .def(py::init<>())
        .def_readwrite("region_a", &RegionPair::region_a)
        .def_readwrite("region_b", &RegionPair::region_b);

    py::class_<BorderEdgeSummary>(m, "BorderEdgeSummary")
        .def_readonly("regions", &BorderEdgeSummary::regions)
        .def_readonly("edge_count", &BorderEdgeSummary::edge_count)
        .def_readonly("total_weight", &BorderEdgeSummary::total_weight)
        .def_readonly("min_weight", &BorderEdgeSummary::min_weight)
        .def_readonly("max_weight", &BorderEdgeSummary::max_weight);

    py::class_<BorderEdgeResult>(m, "BorderEdgeResult")
        .def_readonly("total_border_edges", &BorderEdgeResult::total_border_edges)
        .def_readonly("connected_pairs", &BorderEdgeResult::connected_pairs)
        .def_readonly("unassigned_edges", &BorderEdgeResult::unassigned_edges);

    m.def("summarize_border_edges", &summarize_border_edges,
          py::arg("graph"), py::arg("assignment"),
          "Summarize edges crossing region boundaries");

    // --- Graph Coarsening ---

    py::class_<CoarseningConfig>(m, "CoarseningConfig")
        .def(py::init<>())
        .def_readwrite("compute_centroids", &CoarseningConfig::compute_centroids)
        .def_readwrite("min_border_edges", &CoarseningConfig::min_border_edges);

    py::class_<CoarseningResult>(m, "CoarseningResult")
        .def_property_readonly("graph", [](const CoarseningResult& r) -> const ArrayGraph* {
            return r.graph.get();
        }, py::return_value_policy::reference_internal)
        .def_readonly("region_labels", &CoarseningResult::region_labels)
        .def_readonly("region_ids", &CoarseningResult::region_ids)
        .def_readonly("node_counts", &CoarseningResult::node_counts)
        .def_readonly("internal_edge_counts", &CoarseningResult::internal_edge_counts);

    m.def("coarsen_graph", &coarsen_graph,
          py::arg("graph"), py::arg("assignment"), py::arg("border_edges"),
          py::arg("config") = CoarseningConfig{},
          "Coarsen graph by collapsing regions to single nodes");

    // --- BlockedCHQuery ---

    py::class_<BlockedCHQuery>(m, "BlockedCHQuery")
        .def(py::init<const ContractionResult&, const ShortcutIndex&, const ArrayGraph&>(),
             py::arg("ch"), py::arg("idx"), py::arg("graph"),
             py::keep_alive<1, 2>(), py::keep_alive<1, 3>(),
             py::keep_alive<1, 4>())  // stores ch/idx/graph by ref — keep all three alive
        .def("distance_blocking", &BlockedCHQuery::distance_blocking,
             py::arg("source"), py::arg("target"), py::arg("blocked_edges"),
             "Distance query with blocked edges. A (u, v) pair blocks every parallel edge u->v.")
        .def("distance_blocking_edges", &BlockedCHQuery::distance_blocking_edges,
             py::arg("source"), py::arg("target"), py::arg("blocked_edges"),
             "Distance query with individual edges blocked, by index in Graph.to_coo() order. "
             "Blocking one of several parallel edges leaves the others open.");

    // --- Graph edge access ---

    m.def("outgoing_edges", [](const ArrayGraph& g, NodeID node)
              -> std::vector<std::pair<NodeID, Weight>> {
        auto targets = g.outgoing_targets(node);
        auto weights = g.outgoing_weights(node);
        std::vector<std::pair<NodeID, Weight>> result;
        for (size_t i = 0; i < targets.size(); ++i)
            result.push_back({targets[i], weights[i]});
        return result;
    }, py::arg("graph"), py::arg("node"),
       "Get outgoing edges as (target, weight) pairs");

    // --- OSM graph loading ---

#ifdef GRAVEL_HAS_OSMIUM
    py::class_<SpeedProfile>(m, "SpeedProfile")
        .def_static("car", &SpeedProfile::car);

    py::class_<OSMConfig> osm_cfg(m, "OSMConfig");
    def_path(osm_cfg, "pbf_path", &OSMConfig::pbf_path);
    osm_cfg.def(py::init<>())
        .def_readwrite("speed_profile", &OSMConfig::speed_profile)
        .def_readwrite("bidirectional", &OSMConfig::bidirectional);

    m.def("load_osm_graph", [](const FilePath& pbf_path,
                                const std::unordered_map<std::string, double>& speed_profile)
              -> std::shared_ptr<ArrayGraph> {
        OSMConfig cfg;
        cfg.pbf_path = pbf_path.value;
        cfg.speed_profile = speed_profile;
        return std::shared_ptr<ArrayGraph>(load_osm_graph(cfg).release());
    }, py::arg("pbf_path"), py::arg("speed_profile"),
       "Load a road network from an OSM .pbf file",
       py::call_guard<py::gil_scoped_release>());

    // Per-edge OSM tag store, indexed in CSR edge order (aligned with Graph.to_coo()).
    py::class_<EdgeMetadata>(m, "EdgeMetadata")
        .def_property_readonly("keys", [](const EdgeMetadata& md) {
            return md.tag_keys;
        }, "Available tag keys, e.g. ['bridge', 'highway', 'lanes', 'maxspeed', 'name', ...].")
        .def("get", [](const EdgeMetadata& md, const std::string& key) {
            return md.get(key);
        }, py::arg("key"),
           "Per-edge values for `key` in CSR edge order (empty string where the tag is absent "
           "on that edge). Returns an empty list if no edge carries the key.")
        .def("has", &EdgeMetadata::has, py::arg("key"))
        .def("__contains__", &EdgeMetadata::has, py::arg("key"))
        .def("__getitem__", [](const EdgeMetadata& md, const std::string& key) {
            if (!md.has(key)) throw py::key_error(key);
            return md.get(key);
        }, py::arg("key"))
        .def("__repr__", [](const EdgeMetadata& md) {
            std::string s = "EdgeMetadata(keys=[";
            for (size_t i = 0; i < md.tag_keys.size(); ++i) {
                if (i) s += ", ";
                s += "'" + md.tag_keys[i] + "'";
            }
            return s + "])";
        });

    m.def("load_osm_graph_with_metadata", [](const FilePath& pbf_path,
                const std::unordered_map<std::string, double>& speed_profile,
                bool bidirectional) -> py::tuple {
        OSMConfig cfg;
        cfg.pbf_path = pbf_path.value;
        cfg.speed_profile = speed_profile;
        cfg.bidirectional = bidirectional;
        // Release the GIL only for the heavy C++ load; re-acquire before building the
        // Python tuple (py::make_tuple needs the GIL held).
        OSMLoadResult res;
        {
            py::gil_scoped_release release;
            res = load_osm_graph_with_labels(cfg);
        }
        std::shared_ptr<ArrayGraph> graph(res.graph.release());
        return py::make_tuple(graph, std::move(res.metadata));
    }, py::arg("pbf_path"),
       py::arg("speed_profile") = SpeedProfile::car(),
       py::arg("bidirectional") = true,
       "Load an OSM .pbf, returning (Graph, EdgeMetadata). The metadata preserves per-edge "
       "OSM tags (highway, lanes, maxspeed, name, surface, bridge, tunnel, ref) in CSR edge "
       "order, aligned with Graph.to_coo().");

    // --- Capacity model (HCM-style per-edge throughput from OSM metadata) ---
    py::class_<CapacityConfig>(m, "CapacityConfig")
        .def(py::init<>())
        .def_readwrite("per_lane_capacity", &CapacityConfig::per_lane_capacity,
                       "PCE/hour/lane by OSM highway class (overridable / sweepable).")
        .def_readwrite("default_lanes", &CapacityConfig::default_lanes,
                       "Assumed lane count by highway class when the `lanes` tag is absent.")
        .def_readwrite("fallback_capacity", &CapacityConfig::fallback_capacity,
                       "Capacity for unmapped highway classes.")
        .def_static("hcm", &CapacityConfig::hcm,
                    "Citable HCM-style defaults (motorway ~2200 down to service ~400 PCE/h/lane).");

    m.def("estimate_capacity", &estimate_capacity,
          py::arg("metadata"), py::arg("config") = CapacityConfig::hcm(),
          "Per-edge capacity (PCE/hour) in CSR edge order (aligned with Graph.to_coo()): "
          "lanes x per-lane-capacity(highway class). Feed the result into fragility ranking as "
          "an edge_capacity array. The constants are a disclosed, sweepable assumption.");
#endif

    // --- GeoJSON / tabular export ---

    m.def("route_to_geojson", [](const ArrayGraph& graph, const std::vector<NodeID>& path,
                                  const FragilityResult* fragility) -> std::string {
        return path_to_geojson(graph, path, fragility).dump();
    }, py::arg("graph"), py::arg("path"), py::arg("fragility") = nullptr,
       "Serialize a route path to a GeoJSON LineString Feature (string). If a FragilityResult "
       "is supplied, its bottleneck/distance properties are attached.");

    m.def("location_fragility_to_geojson", [](const LocationFragilityResult& result,
                                               Coord center) -> std::string {
        return location_fragility_to_geojson(result, center).dump();
    }, py::arg("result"), py::arg("center"),
       "Serialize a LocationFragilityResult to a GeoJSON FeatureCollection (string).");

    m.def("write_fragility_jsonl",
          [](const std::vector<FragilityResult>& results,
             const std::vector<std::pair<NodeID, NodeID>>& od_pairs, const FilePath& path) {
              write_fragility_jsonl(results, od_pairs, path);
          },
          py::arg("results"), py::arg("od_pairs"), py::arg("path"),
          "Write batch fragility results to JSON Lines (.jsonl). Always available (no Arrow).");

#ifdef GRAVEL_HAS_ARROW
    m.attr("HAS_ARROW") = true;
    m.def("write_fragility_parquet",
          [](const std::vector<FragilityResult>& results,
             const std::vector<std::pair<NodeID, NodeID>>& od_pairs, const FilePath& path) {
              write_fragility_parquet(results, od_pairs, path);
          },
          py::arg("results"), py::arg("od_pairs"), py::arg("path"),
          "Write batch fragility results to Parquet (requires Arrow-enabled build).");
    m.def("write_county_fragility_parquet",
          [](const std::vector<CountyFragilityResult>& results,
             const std::vector<std::string>& labels, const FilePath& path) {
              write_county_fragility_parquet(results, labels, path);
          },
          py::arg("results"), py::arg("labels"), py::arg("path"),
          "Write county fragility results to Parquet (requires Arrow-enabled build).");
    m.def("write_betweenness_parquet",
          [](const BetweennessResult& result, const ArrayGraph& graph, const FilePath& path) {
              write_betweenness_parquet(result, graph, path);
          },
          py::arg("result"), py::arg("graph"), py::arg("path"),
          "Write edge betweenness scores to Parquet (requires Arrow-enabled build).");
#else
    m.attr("HAS_ARROW") = false;
#endif

    // --- Parallelism / runtime info ---
    // `HAS_OPENMP` is the supported way to tell whether the parallel kernels
    // (fragility, betweenness, distance matrices) actually run multi-threaded.
    // A build without OpenMP runs every kernel serially.
#ifdef GRAVEL_HAS_OPENMP
    m.attr("HAS_OPENMP") = true;
    m.def("max_threads", []() { return omp_get_max_threads(); },
          "Maximum number of threads the parallel kernels may use.");
    m.def("set_max_threads", [](int n) { omp_set_num_threads(n < 1 ? 1 : n); },
          py::arg("n"),
          "Cap the threads used by the parallel kernels (>=1). Useful for "
          "reproducible runs and to avoid oversubscription under a process pool.");
#else
    m.attr("HAS_OPENMP") = false;
    m.def("max_threads", []() { return 1; },
          "Maximum threads (always 1 — this build has no OpenMP; see gravel.HAS_OPENMP).");
    m.def("set_max_threads", [](int) {}, py::arg("n"),
          "No-op — this build has no OpenMP (see gravel.HAS_OPENMP).");
#endif

    // --- Region serialization ---

    m.def("save_region_assignment", [](const RegionAssignment& assignment, const FilePath& path) {
              save_region_assignment(assignment, path);
          },
          py::arg("assignment"), py::arg("path"),
          "Save a RegionAssignment to a binary file");

    m.def("load_region_assignment",
          [](const FilePath& path) { return load_region_assignment(path); },
          py::arg("path"),
          "Load a RegionAssignment from a binary file");

    // --- Reduced graph (generic, from gravel-simplify) ---

    py::class_<ReducedGraphConfig> rg_cfg(m, "ReducedGraphConfig");
    py::enum_<ReducedGraphConfig::Centrality>(rg_cfg, "Centrality")
        .value("GEOMETRIC_CENTROID", ReducedGraphConfig::Centrality::GEOMETRIC_CENTROID)
        .value("HIGHEST_DEGREE", ReducedGraphConfig::Centrality::HIGHEST_DEGREE)
        .value("PROVIDED", ReducedGraphConfig::Centrality::PROVIDED);
    rg_cfg.def(py::init<>())
        .def_readwrite("method", &ReducedGraphConfig::method)
        .def_readwrite("precomputed_centrals", &ReducedGraphConfig::precomputed_centrals)
        .def_readwrite("seed", &ReducedGraphConfig::seed);

    py::class_<ReducedGraph>(m, "ReducedGraph")
        .def_property_readonly("graph", [](const ReducedGraph& r) -> const ArrayGraph* {
            return r.graph.get();
        }, py::return_value_policy::reference_internal)
        .def_readonly("node_region", &ReducedGraph::node_region)
        .def_readonly("is_central", &ReducedGraph::is_central)
        .def_readonly("central_of", &ReducedGraph::central_of)
        .def_readonly("reduced_to_original", &ReducedGraph::reduced_to_original)
        .def_readonly("original_to_reduced", &ReducedGraph::original_to_reduced)
        .def("valid", &ReducedGraph::valid);

    m.def("build_reduced_geography_graph", &build_reduced_geography_graph,
          py::arg("graph"), py::arg("ch"), py::arg("assignment"), py::arg("border"),
          py::arg("config") = ReducedGraphConfig{},
          "Build a reduced graph from a RegionAssignment (adapter over build_reduced_graph)");

    // --- Inter-region progressive fragility (generic, from gravel-fragility) ---

    py::class_<InterRegionFragilityConfig>(m, "InterRegionFragilityConfig")
        .def(py::init<>())
        .def_readwrite("k_max", &InterRegionFragilityConfig::k_max)
        .def_readwrite("monte_carlo_runs", &InterRegionFragilityConfig::monte_carlo_runs)
        .def_readwrite("seed", &InterRegionFragilityConfig::seed);

    py::class_<InterRegionLevel>(m, "InterRegionLevel")
        .def_readonly("k", &InterRegionLevel::k)
        .def_readonly("mean_seconds", &InterRegionLevel::mean_seconds)
        .def_readonly("std_seconds", &InterRegionLevel::std_seconds)
        .def_readonly("disconnected_frac", &InterRegionLevel::disconnected_frac)
        .def_readonly("run_values", &InterRegionLevel::run_values);

    py::class_<InterRegionPairResult>(m, "InterRegionPairResult")
        .def_readonly("source_region", &InterRegionPairResult::source_region)
        .def_readonly("target_region", &InterRegionPairResult::target_region)
        .def_readonly("baseline_seconds", &InterRegionPairResult::baseline_seconds)
        .def_readonly("curve", &InterRegionPairResult::curve)
        .def_readonly("auc_inflation", &InterRegionPairResult::auc_inflation)
        .def_readonly("auc_disconnection", &InterRegionPairResult::auc_disconnection)
        .def_readonly("shared_border_edges", &InterRegionPairResult::shared_border_edges)
        .def_readonly("k_used", &InterRegionPairResult::k_used);

    py::class_<InterRegionFragilityResult>(m, "InterRegionFragilityResult")
        .def_readonly("pairs", &InterRegionFragilityResult::pairs);

    m.def("inter_region_fragility", &inter_region_fragility,
          py::arg("reduced"), py::arg("config") = InterRegionFragilityConfig{},
          "Progressive fragility analysis between adjacent regions on a ReducedGraph",
          py::call_guard<py::gil_scoped_release>());

    // ===== Dataset catalog / info-pull (2.6) =====
    py::enum_<DatasetKind>(m, "DatasetKind")
        .value("NETWORK", DatasetKind::NETWORK)
        .value("BOUNDARY", DatasetKind::BOUNDARY)
        .value("HAZARD_OVERLAY", DatasetKind::HAZARD_OVERLAY)
        .value("ATTRIBUTE_OVERLAY", DatasetKind::ATTRIBUTE_OVERLAY);

    py::enum_<Domain>(m, "Domain")
        .value("GENERIC", Domain::GENERIC)
        .value("ADMINISTRATIVE", Domain::ADMINISTRATIVE)
        .value("ROAD", Domain::ROAD)
        .value("POWER", Domain::POWER)
        .value("INTERNET", Domain::INTERNET)
        .value("AIR", Domain::AIR)
        .value("TRANSIT", Domain::TRANSIT)
        .value("FLOOD", Domain::FLOOD)
        .value("WILDFIRE", Domain::WILDFIRE)
        .value("EARTHQUAKE", Domain::EARTHQUAKE)
        .value("HURRICANE", Domain::HURRICANE)
        .value("TORNADO", Domain::TORNADO)
        .value("DROUGHT", Domain::DROUGHT)
        .value("MULTI_HAZARD", Domain::MULTI_HAZARD);

    py::enum_<Geometry>(m, "Geometry")
        .value("NONE", Geometry::NONE)
        .value("POINT", Geometry::POINT)
        .value("LINE", Geometry::LINE)
        .value("POLYGON", Geometry::POLYGON)
        .value("RASTER", Geometry::RASTER);

    // Temporal is a combinable bitmask (a source can be SNAPSHOT | HISTORICAL).
    py::enum_<Temporal>(m, "Temporal", py::arithmetic())
        .value("NONE", Temporal::NONE)
        .value("SNAPSHOT", Temporal::SNAPSHOT)
        .value("HISTORICAL", Temporal::HISTORICAL)
        .value("ANNUALIZED", Temporal::ANNUALIZED);

    py::enum_<Coverage>(m, "Coverage")
        .value("NONE", Coverage::NONE)
        .value("US", Coverage::US)
        .value("GLOBAL", Coverage::GLOBAL);

    py::enum_<Access>(m, "Access")
        .value("FETCHER", Access::FETCHER)
        .value("BYO", Access::BYO)
        .value("BUNDLED", Access::BUNDLED);

    // Feature is a combinable bitmask of per-edge/per-node capabilities.
    py::enum_<Feature>(m, "Feature", py::arithmetic())
        .value("NONE", Feature::NONE)
        .value("NODE_COORDS", Feature::NODE_COORDS)
        .value("EDGE_GEOMETRY", Feature::EDGE_GEOMETRY)
        .value("CAPACITY", Feature::CAPACITY)
        .value("LANES", Feature::LANES)
        .value("SPEED", Feature::SPEED)
        .value("ROAD_CLASS", Feature::ROAD_CLASS)
        .value("ONEWAY", Feature::ONEWAY)
        .value("SEVERITY", Feature::SEVERITY)
        .value("HAZARD_PROB", Feature::HAZARD_PROB);

    py::class_<DatasetInfo>(m, "DatasetInfo")
        .def_readonly("id", &DatasetInfo::id)
        .def_readonly("name", &DatasetInfo::name)
        .def_readonly("kind", &DatasetInfo::kind)
        .def_readonly("domain", &DatasetInfo::domain)
        .def_readonly("features", &DatasetInfo::features)
        .def_readonly("geometry", &DatasetInfo::geometry)
        .def_readonly("temporal", &DatasetInfo::temporal)
        .def_readonly("coverage", &DatasetInfo::coverage)
        .def_readonly("versioning", &DatasetInfo::versioning)
        .def_readonly("source_url", &DatasetInfo::source_url)
        .def_readonly("field_docs_url", &DatasetInfo::field_docs_url)
        .def_readonly("license", &DatasetInfo::license)
        .def_readonly("access", &DatasetInfo::access);

    m.def("dataset_catalog", &dataset_catalog,
          "The catalog of natively-supported datasets, as a list of DatasetInfo. "
          "Pure metadata; the Python gravel.datasets layer annotates runtime availability.");

    // ===== Network substrates (2.7) =====
    // Each loader returns (Graph, capacity): capacity is a per-edge list, empty
    // when the source carries none. The C++ NetworkGraph's unique_ptr graph is
    // moved into a shared_ptr for the Python Graph.
    py::enum_<ItdkLinkExpansion>(m, "ItdkLinkExpansion")
        .value("CLIQUE", ItdkLinkExpansion::CLIQUE)
        .value("STAR", ItdkLinkExpansion::STAR);

    py::class_<ItdkConfig> itdk_cfg(m, "ItdkConfig");
    def_path(itdk_cfg, "nodes_path", &ItdkConfig::nodes_path);
    def_path(itdk_cfg, "links_path", &ItdkConfig::links_path);
    def_path(itdk_cfg, "nodes_geo_path", &ItdkConfig::nodes_geo_path);
    itdk_cfg.def(py::init<>())
        .def_readwrite("expansion", &ItdkConfig::expansion)
        .def_readwrite("drop_placeholder_nodes", &ItdkConfig::drop_placeholder_nodes);

    py::class_<GtfsCapacityModel>(m, "GtfsCapacityModel")
        .def(py::init<>())
        .def_readwrite("bus", &GtfsCapacityModel::bus)
        .def_readwrite("tram", &GtfsCapacityModel::tram)
        .def_readwrite("subway", &GtfsCapacityModel::subway)
        .def_readwrite("rail", &GtfsCapacityModel::rail)
        .def_readwrite("ferry", &GtfsCapacityModel::ferry)
        .def_readwrite("lift", &GtfsCapacityModel::lift)
        .def_readwrite("other", &GtfsCapacityModel::other);

    py::class_<GtfsConfig> gtfs_cfg(m, "GtfsConfig");
    def_path(gtfs_cfg, "dir", &GtfsConfig::dir);
    gtfs_cfg.def(py::init<>())
        .def_readwrite("capacity_model", &GtfsConfig::capacity_model)
        .def_readwrite("window_hours", &GtfsConfig::window_hours);

    auto net_result = [](NetworkGraph ng) {
        return py::make_tuple(std::shared_ptr<ArrayGraph>(std::move(ng.graph)), ng.capacity);
    };

    m.def("load_gridsfm_network", [net_result](const FilePath& path) {
        return net_result(load_gridsfm_network(path));
    }, py::arg("model_json_path"), "Load a GridSFM power-grid model JSON -> (Graph, capacity in MVA).");

    m.def("load_opfdata_graph", [net_result](const FilePath& path) {
        return net_result(load_opfdata_graph(path));
    }, py::arg("json_path"), "Load an OPFData example JSON -> (Graph, capacity in MVA).");

    m.def("load_openflights_network",
          [net_result](const FilePath& airports, const FilePath& routes,
                       bool collapse_parallel, bool drop_codeshare) {
              return net_result(load_openflights_network(airports, routes, collapse_parallel,
                                                         drop_codeshare));
          },
          py::arg("airports_path"), py::arg("routes_path"),
          py::arg("collapse_parallel") = true, py::arg("drop_codeshare") = true,
          "Load OpenFlights airports.dat + routes.dat -> (Graph, empty capacity).");

    m.def("load_openflights_network_ex",
          [](const FilePath& airports, const FilePath& routes,
             bool collapse_parallel, bool drop_codeshare) {
              std::vector<std::string> node_iata;
              NetworkGraph ng = load_openflights_network(airports, routes, collapse_parallel,
                                                         drop_codeshare, &node_iata);
              return py::make_tuple(std::shared_ptr<ArrayGraph>(std::move(ng.graph)),
                                    ng.capacity, node_iata);
          },
          py::arg("airports_path"), py::arg("routes_path"),
          py::arg("collapse_parallel") = true, py::arg("drop_codeshare") = true,
          "OpenFlights load that also returns node->IATA codes for the T-100 overlay.");

    m.def("load_caida_itdk", [net_result](const ItdkConfig& config) {
        return net_result(load_caida_itdk(config));
    }, py::arg("config"), "Load a CAIDA ITDK release (ItdkConfig) -> (Graph, empty capacity).");

    m.def("load_gtfs_network", [net_result](const GtfsConfig& config) {
        return net_result(load_gtfs_network(config));
    }, py::arg("config"), "Load a GTFS feed directory (GtfsConfig) -> (Graph, capacity in persons/hr).");

}
