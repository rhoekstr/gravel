"""Sphinx configuration for Gravel documentation."""

# The API pages come from the installed package, compiled extension included:
#   pip install . -r docs/requirements.txt

project = "Gravel"
copyright = "2026, Robert Hoekstra"
author = "Robert Hoekstra"
release = "5.3.0"
version = "5.0"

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
    "sphinxext.opengraph",        # Page descriptions and share previews
    "sphinx_sitemap",             # sitemap.xml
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
exclude_patterns = ["_build", "Thumbs.db", ".DS_Store", "PUBLISHING.md"]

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
html_title = "Gravel documentation"
html_baseurl = "https://rhoekstr.github.io/gravel/"  # canonical links
html_static_path = ["_static"]
html_copy_source = False  # raw copies of the pages compete with them in search results
html_favicon = "_static/favicon.svg"

html_theme_options = {
    "collapse_navigation": False,
    "sticky_navigation": True,
    "navigation_depth": 4,
    "style_external_links": True,
}

# ============================================================
# Search and share previews
# ============================================================
not_content = ["search.html", "genindex.html", "py-modindex.html"]
sitemap_url_scheme = "{link}"
sitemap_excludes = [*not_content, "_modules/*"]


def setup(app):
    """Keep the search and index pages out of search engines."""

    def add_noindex(app, pagename, templatename, context, doctree):
        if f"{pagename}.html" in not_content:
            context["metatags"] = context.get("metatags", "") + '<meta name="robots" content="noindex" />'

    app.connect("html-page-context", add_noindex)


ogp_site_url = html_baseurl
ogp_site_name = html_title
ogp_image = "_static/preview.jpg"
ogp_image_alt = (
    "A green highway sign asks “When the roads close, who gets cut off?” above a map "
    "of western North Carolina showing which places lose their route to a hospital. "
    "Roads © OpenStreetMap contributors."
)
ogp_custom_meta_tags = [
    '<meta property="og:image:width" content="1200" />',
    '<meta property="og:image:height" content="630" />',
    '<meta name="twitter:card" content="summary_large_image" />',
]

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
