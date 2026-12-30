cmake_minimum_required(VERSION 3.24)  # 3.24: FetchContent FIND_PACKAGE_ARGS
project(Gravel VERSION 5.2.0 LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_EXPORT_COMPILE_COMMANDS ON)

# Build all static libraries as position-independent code so they can be
# linked into the Python extension shared library (_gravel.so). Without this,
# GCC on Linux rejects the link with "can not be used when making a shared
# object; recompile with -fPIC".
set(CMAKE_POSITION_INDEPENDENT_CODE ON)

# Windows-only: tame <windows.h> preprocessor pollution. Without NOMINMAX
# Windows defines min/max as macros, which breaks any code using
# std::numeric_limits<T>::min() / ::max() — most notably libosmium's
# osmium/osm/location.hpp and osmium/util/minmax.hpp. WIN32_LEAN_AND_MEAN
# trims away the unused COM/OLE/RPC/crypto API surface that otherwise
# bloats every compile unit that transitively sees a Windows header.
# Already set locally in src/io/mapped_file.cpp; making it project-wide
# prevents recurrences when new code picks up a Windows-header-pulling
# dependency.
if(WIN32)
    add_compile_definitions(NOMINMAX WIN32_LEAN_AND_MEAN)
endif()

option(GRAVEL_BUILD_CLI      "Build CLI executable"        ON)
option(GRAVEL_BUILD_PYTHON   "Build Python bindings"       OFF)
option(GRAVEL_BUILD_TESTS    "Build tests"                 ON)
option(GRAVEL_BUILD_BENCH    "Build benchmarks"            OFF)
# GRAVEL_USE_OSMIUM accepts three values (see cmake/OsmiumDetect.cmake for
# the normalization logic):
#   AUTO (default) — enable if libosmium is found, disable gracefully if not
#   ON             — hard-require libosmium (error if missing)
#   OFF            — never enable OSM, even if libosmium is available
set(GRAVEL_USE_OSMIUM "AUTO" CACHE STRING
    "Build OSM graph support: AUTO (detect), ON (require), OFF (never)")
set_property(CACHE GRAVEL_USE_OSMIUM PROPERTY STRINGS "AUTO" "ON" "OFF")
option(GRAVEL_USE_ARROW      "Build Arrow/Parquet output"  OFF)
option(GRAVEL_ENABLE_LTO     "Enable link-time optimization" OFF)
option(GRAVEL_ENABLE_PGO     "Enable profile-guided optimization (set GRAVEL_PGO_DIR)" OFF)

# PGO/LTO build flags
if(GRAVEL_ENABLE_LTO)
    include(CheckIPOSupported)
    check_ipo_supported(RESULT lto_supported)
    if(lto_supported)
        set(CMAKE_INTERPROCEDURAL_OPTIMIZATION ON)
    else()
        message(WARNING "LTO requested but not supported by this compiler")
    endif()
endif()

if(GRAVEL_ENABLE_PGO)
    if(NOT GRAVEL_PGO_DIR)
        set(GRAVEL_PGO_DIR "${CMAKE_BINARY_DIR}/pgo_profiles")
    endif()
    if(GRAVEL_PGO_GENERATE)
        add_compile_options(-fprofile-generate=${GRAVEL_PGO_DIR})
        add_link_options(-fprofile-generate=${GRAVEL_PGO_DIR})
    else()
        add_compile_options(-fprofile-use=${GRAVEL_PGO_DIR} -fprofile-correction)
        add_link_options(-fprofile-use=${GRAVEL_PGO_DIR})
    endif()
endif()

include(cmake/Dependencies.cmake)
include(cmake/OsmiumDetect.cmake)

# ===========================================================================
# Sub-library targets — strict dependency DAG:
#   gravel-core → (nothing)
#   gravel-ch → gravel-core
#   gravel-simplify → gravel-core, gravel-ch
#   gravel-fragility → gravel-core, gravel-ch, gravel-simplify
#   gravel-geo → gravel-core, gravel-simplify
#   gravel-us → gravel-geo  (placeholder, no sources yet)
#   gravel → INTERFACE linking all of the above
# ===========================================================================

include(${CMAKE_CURRENT_SOURCE_DIR}/cmake/OpenMPDetect.cmake)

# --- gravel-core: graph representation, basic algorithms, utilities ---
add_library(gravel-core
    src/core/array_graph.cpp
    src/core/csv_graph.cpp
    src/core/graph_serialization.cpp
    src/core/hilbert_order.cpp
    src/core/subgraph.cpp
    src/core/edge_geometry.cpp
    src/core/graph_build.cpp
    src/core/priority_queue.cpp
    src/core/four_heap.cpp
    src/core/dijkstra.cpp
    src/core/removal_distances.cpp
    src/core/lca.cpp
    src/core/geo_math.cpp
    src/core/edge_labels.cpp
    src/core/edge_sampler.cpp
    src/core/incremental_sssp.cpp
    src/io/mapped_file.cpp
)
target_compile_features(gravel-core PUBLIC cxx_std_20)  # passed on to projects that link Gravel
target_include_directories(gravel-core PUBLIC
    $<BUILD_INTERFACE:${CMAKE_CURRENT_SOURCE_DIR}/include>
    $<INSTALL_INTERFACE:include>
)
if(OpenMP_CXX_FOUND)
    target_link_libraries(gravel-core PUBLIC OpenMP::OpenMP_CXX)
    # PUBLIC so the flag propagates to every dependent library and the Python bindings.
    target_compile_definitions(gravel-core PUBLIC GRAVEL_HAS_OPENMP)
endif()

# --- gravel-ch: contraction hierarchies, blocked queries, shortcuts ---
add_library(gravel-ch
    src/ch/contraction.cpp
    src/ch/ch_query.cpp
    src/ch/ch_serialization.cpp
    src/ch/shortcut_index.cpp
    src/ch/blocked_ch_query.cpp
    src/ch/landmarks.cpp
)
target_link_libraries(gravel-ch PUBLIC gravel-core)

# --- gravel-simplify: graph simplification, bridge detection ---
add_library(gravel-simplify
    src/simplify/simplify.cpp
    src/simplify/degree2.cpp
    src/simplify/node_weights.cpp
    src/simplify/ch_pruning.cpp
    src/simplify/degradation.cpp
    src/simplify/bridges.cpp
    src/simplify/bridge_classification.cpp
    src/simplify/reduced_graph.cpp
)
target_link_libraries(gravel-simplify PUBLIC gravel-core gravel-ch)

# --- gravel-fragility: all fragility/analysis, spectral metrics, io output ---
add_library(gravel-fragility
    src/fragility/route_fragility.cpp
    src/fragility/edge_fragility.cpp
    src/fragility/hershberger_suri.cpp
    src/fragility/via_path.cpp
    src/fragility/bernstein_approx.cpp
    src/fragility/fragility_filter.cpp
    src/analysis/laplacian.cpp
    src/analysis/algebraic_connectivity.cpp
    src/analysis/betweenness.cpp
    src/analysis/kirchhoff.cpp
    src/analysis/natural_connectivity.cpp
    src/analysis/accessibility.cpp
    src/analysis/county_fragility.cpp
    src/analysis/worst_detour.cpp
    src/analysis/od_sampling.cpp
    src/analysis/location_fragility.cpp
    src/analysis/closure_risk.cpp
    src/analysis/scenario_fragility.cpp
    src/analysis/failure_sampler.cpp
    src/analysis/stochastic_fragility.cpp
    src/analysis/cascade_fragility.cpp
    src/analysis/uncertainty.cpp
    src/analysis/tiled_fragility.cpp
    src/analysis/progressive_fragility.cpp
    src/analysis/progressive_fragility_mc.cpp
    src/analysis/progressive_fragility_greedy.cpp
    src/analysis/network_disruption.cpp
    src/analysis/analysis_context.cpp
    src/fragility/inter_region_fragility.cpp
    src/validation/synthetic_graphs.cpp
    src/validation/validator.cpp
    src/validation/fragility_validator.cpp
    src/io/geojson_output.cpp
    src/io/arrow_output.cpp
)
target_link_libraries(gravel-fragility PUBLIC
    gravel-core gravel-ch gravel-simplify
    Eigen3::Eigen nlohmann_json::nlohmann_json
)

# Spectra: dual-path so it works with either find_package (vcpkg /
# conda-forge / brew) or FetchContent. When find_package succeeds,
# Spectra ships a Spectra::Spectra imported target. When FetchContent
# ran (no system package available), spectra_SOURCE_DIR is populated
# with the git-cloned source and we add its include dir directly.
if(TARGET Spectra::Spectra)
    target_link_libraries(gravel-fragility PUBLIC Spectra::Spectra)
elseif(DEFINED spectra_SOURCE_DIR AND NOT "${spectra_SOURCE_DIR}" STREQUAL "")
    target_include_directories(gravel-fragility PUBLIC
        $<BUILD_INTERFACE:${spectra_SOURCE_DIR}/include>
    )
else()
    message(FATAL_ERROR "Spectra not found via find_package and FetchContent did not populate it either")
endif()
if(GRAVEL_USE_ARROW)
    target_compile_definitions(gravel-fragility PUBLIC GRAVEL_HAS_ARROW)
    target_link_libraries(gravel-fragility PUBLIC Arrow::arrow_shared Parquet::parquet_shared)
endif()

# --- gravel-geo: OSM loading, snapping, elevation, edge confidence ---
add_library(gravel-geo
    src/geo/elevation.cpp
    src/geo/capacity.cpp
    src/geo/edge_confidence.cpp
    src/geo/region_assignment.cpp
    src/geo/geojson_loader.cpp
    src/geo/boundary_nodes.cpp
    src/geo/border_edges.cpp
    src/geo/graph_coarsening.cpp
    src/geo/region_serialization.cpp
    src/geo/geography_skeleton.cpp
    src/snap/edge_index.cpp
    src/snap/snapper.cpp
)
target_link_libraries(gravel-geo PUBLIC gravel-core gravel-simplify nlohmann_json::nlohmann_json)

# --- gravel-datasets: dataset loaders + catalog (OSM, TIGER, hazard-source catalog) ---
# Sits above geo (TIGER wraps geo's geojson_loader; the catalog is pure metadata). OSM's
# parser needs only core + libosmium, but the library links geo PUBLIC so the TIGER header
# (which includes geo/geojson_loader.h) propagates to consumers such as gravel-us.
add_library(gravel-datasets
    src/datasets/catalog.cpp
    src/datasets/net_gridsfm.cpp
    src/datasets/net_opfdata.cpp
    src/datasets/net_caida.cpp
    src/datasets/net_openflights.cpp
    src/datasets/net_gtfs.cpp
)
target_link_libraries(gravel-datasets PUBLIC gravel-core gravel-geo)

if(GRAVEL_OSMIUM_ENABLED)
    # GRAVEL_OSMIUM_ENABLED / GRAVEL_OSMIUM_INCLUDE_DIRS / GRAVEL_OSMIUM_VERSION
    # are set by cmake/OsmiumDetect.cmake — it runs find_package + header
    # fallback + version check + status messaging in one place, so this block
    # just has to wire up the library.
    target_sources(gravel-datasets PRIVATE src/datasets/osm_graph.cpp)
    target_include_directories(gravel-datasets PUBLIC ${GRAVEL_OSMIUM_INCLUDE_DIRS})
    target_compile_definitions(gravel-datasets PUBLIC GRAVEL_HAS_OSMIUM)

    # libosmium's OSM readers need these at runtime. zlib is required by
    # PBF; expat drives XML parsing; bz2 and lz4 are optional compression
    # formats and libosmium functions without them (we just emit a warning).
    find_package(ZLIB REQUIRED)
    find_package(BZip2 QUIET)
    find_package(EXPAT QUIET)
    target_link_libraries(gravel-datasets PUBLIC ZLIB::ZLIB)
    if(BZip2_FOUND)
        target_link_libraries(gravel-datasets PUBLIC BZip2::BZip2)
    endif()
    if(EXPAT_FOUND)
        target_link_libraries(gravel-datasets PUBLIC ${EXPAT_LIBRARIES})
    endif()
    # lz4 is an optional PBF compression codec. Off by default on wheels
    # because on GHA's macos runners /opt/homebrew/lib/liblz4.dylib targets
    # the current macOS (15+), breaking delocate for our 11.0 wheel target.
    # Source builds and conda-forge enable it.
    option(GRAVEL_OSMIUM_LZ4 "Link libosmium's optional lz4 PBF codec" ON)
    if(GRAVEL_OSMIUM_LZ4)
        find_library(LZ4_LIBRARY lz4 PATHS /opt/homebrew/lib /usr/local/lib)
        if(LZ4_LIBRARY)
            target_link_libraries(gravel-datasets PUBLIC ${LZ4_LIBRARY})
        endif()
    endif()
endif()

# --- gravel-us: US-specific specializations (placeholder) ---
add_library(gravel-us INTERFACE)
target_link_libraries(gravel-us INTERFACE gravel-geo gravel-datasets)

# --- gravel: convenience target linking all sub-libraries ---
add_library(gravel INTERFACE)
target_link_libraries(gravel INTERFACE
    gravel-core gravel-ch gravel-simplify gravel-fragility gravel-geo gravel-datasets gravel-us
)

if(GRAVEL_BUILD_CLI)
    add_subdirectory(cli)
endif()

if(GRAVEL_BUILD_PYTHON)
    add_subdirectory(python)
endif()

if(GRAVEL_BUILD_TESTS)
    enable_testing()
    add_subdirectory(tests)
endif()

if(GRAVEL_BUILD_BENCH)
    add_subdirectory(bench)
endif()
