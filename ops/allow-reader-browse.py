"""Add only read-only category/all-page navigation to the existing site allowlist.

Back up LocalSettings.php before use. Keep the existing inode for Docker file mounts.
"""

import argparse
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("settings", type=Path)
args = parser.parse_args()
source = args.settings.read_text()
old = "\t'Search', 'Randompage',"
new = old + " 'Categories', 'Allpages',"
if new in source:
    print("Already enabled: Categories, Allpages")
elif source.count(old) == 1:
    args.settings.write_text(source.replace(old, new))
    print("Enabled read-only navigation: Categories, Allpages")
else:
    raise SystemExit("Expected allowlist not found; inspect settings before applying")
