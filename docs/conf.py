"""Sphinx configuration for Gravel documentation."""

# The API pages come from the installed package, compiled extension included:
#   pip install . -r docs/requirements.txt

project = "Gravel"
copyright = "2026, Robert Hoekstra"
author = "Robert Hoekstra"
release = "4.1.0"
version = "4.0"

# ============================================================
# Extensions
# ============================================================
extensions = [
    "sphinx.ext.autodoc",
    "sphinx.ext.napoleon",        # Google/NumPy style docstrings
    "sphinx.ext.viewcode",
    "sphinx.ext.intersphinx",
    "sphinx.ext.todo",
    "sphinx_autodoc_typehints",
    "myst_parser",                # Markdown support
    "sphinx_copybutton",          # Copy button on code blocks
]

# Myst configuration
myst_enable_extensions = [
    "colon_fence",
    "deflist",
    "tasklist",
    "linkify",
]

myst_heading_anchors = 4  # REFERENCE.md links to its own headings

# ============================================================
# Source files
# ============================================================
source_suffix = {
    ".rst": "restructuredtext",
    ".md": "markdown",
}
master_doc = "index"
exclude_patterns = ["_build", "Thumbs.db", ".DS_Store"]

# ============================================================
# Autodoc
# ============================================================
autodoc_default_options = {
    "members": True,
    "member-order": "bysource",
    "special-members": "__init__",
    "undoc-members": True,
    "exclude-members": "__weakref__",
}
autodoc_typehints = "description"

# ============================================================
# HTML output
# ============================================================
html_theme = "sphinx_rtd_theme"
html_title = "Gravel Documentation"

html_theme_options = {
    "collapse_navigation": False,
    "sticky_navigation": True,
    "navigation_depth": 4,
    "style_external_links": True,
}

# ============================================================
# Intersphinx
# ============================================================
intersphinx_mapping = {
    "python": ("https://docs.python.org/3", None),
    "numpy": ("https://numpy.org/doc/stable/", None),
    "geopandas": ("https://geopandas.org/en/stable/", None),
    "shapely": ("https://shapely.readthedocs.io/en/stable/", None),
}

# ============================================================
# Todo
# ============================================================
todo_include_todos = True
