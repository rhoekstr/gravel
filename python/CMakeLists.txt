pybind11_add_module(_gravel
    bindings.cpp
)

target_link_libraries(_gravel PRIVATE gravel)

# For local builds (cmake --build build), place _gravel next to the Python source
# package so `PYTHONPATH=python python3 -c "import gravel"` works. Package builds
# get it from install() below.
if(NOT SKBUILD)
    set_target_properties(_gravel PROPERTIES
        LIBRARY_OUTPUT_DIRECTORY ${CMAKE_SOURCE_DIR}/python/gravel)
endif()

# Install into the gravel package directory so `import gravel` finds
# _gravel via the package-relative import (from ._gravel import ...).
install(TARGETS _gravel
    LIBRARY DESTINATION gravel COMPONENT python
    RUNTIME DESTINATION gravel COMPONENT python
    ARCHIVE DESTINATION gravel COMPONENT python)
