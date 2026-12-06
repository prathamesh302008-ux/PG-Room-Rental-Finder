from pathlib import Path
import re

for p in Path("templates").rglob("*.html"):
    content = p.read_text(encoding="utf-8")

    updated = re.sub(
        r"""{% url\s+(['"])home\1\s*%}""",
        "{% url 'accounts:home' %}",
        content
    )

    if updated != content:
        p.write_text(updated, encoding="utf-8")
        print("FIXED:", p)

print("URL FIX COMPLETE")