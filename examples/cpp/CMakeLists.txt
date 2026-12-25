# Builds the C++ examples against this checkout:
#   cmake -S examples/cpp -B build-examples -DCMAKE_BUILD_TYPE=Release
#   cmake --build build-examples -j
cmake_minimum_required(VERSION 3.24)
project(GravelExamples LANGUAGES CXX)

set(GRAVEL_BUILD_TESTS OFF)
set(GRAVEL_BUILD_CLI OFF)
set(GRAVEL_BUILD_PYTHON OFF)
set(GRAVEL_BUILD_BENCH OFF)
add_subdirectory(${CMAKE_CURRENT_SOURCE_DIR}/../.. gravel EXCLUDE_FROM_ALL)

add_executable(basic_routing 01_basic_routing.cpp)
target_link_libraries(basic_routing PRIVATE gravel)

# The other examples read OSM files, so they need a Gravel that found libosmium.
get_directory_property(HAS_OSM DIRECTORY ${CMAKE_CURRENT_SOURCE_DIR}/../.. DEFINITION GRAVEL_OSMIUM_ENABLED)
if(HAS_OSM)
    add_executable(location_fragility 02_location_fragility.cpp)
    target_link_libraries(location_fragility PRIVATE gravel)
    add_executable(simplify_region test_appalachia.cpp)
    target_link_libraries(simplify_region PRIVATE gravel)
endif()
