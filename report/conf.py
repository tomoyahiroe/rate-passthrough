import json
import pathlib

project = "日本銀行の利上げと預金金利の転嫁"
author = "廣江 友哉"
language = "ja"
extensions = ["myst_parser"]
myst_enable_extensions = ["colon_fence", "substitution", "dollarmath", "deflist", "amsmath"]
myst_substitutions = json.loads((pathlib.Path(__file__).parent / "_generated" / "values.json").read_text())
exclude_patterns = ["_build", "_generated", ".env", ".env/**", ".font", ".font/**", "README.md"]
# Plain built-in theme + print stylesheet: the HTML is only an intermediate for the PDF (see build.sh).
html_theme = "basic"
html_title = "日本銀行の利上げは預金金利にどれだけ、どの速さで転嫁されるか(中間報告)"
html_static_path = ["_static", ".font/share/fonts/truetype"]
html_css_files = ["paper.css"]
html_show_sourcelink = False
html_copy_source = False
html_sidebars = {"**": []}
numfig = True
numfig_format = {"figure": "図%s", "table": "表%s", "code-block": "リスト%s"}
math_numfig = True
math_eqref_format = "式({number})"
