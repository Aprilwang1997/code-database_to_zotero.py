# code-database_to_zotero.py
Tools &amp; guide for importing database (SSRN、RePec IDEAS、OpenAlex) search results into Zotero (RIS/BibTeX workflow).

# SSRN → Zotero (Automation)

This repo contains a GUI automation script that:
1) scans SSRN search results pages,
2) opens each paper in a new tab,
3) triggers Zotero Connector (hotkey) to save the item,
4) closes the tab,
5) logs saved URLs per page.

## Requirements
- Windows/macOS
- Chrome (maximized, fixed zoom e.g. 100%)
- Zotero + Zotero Connector installed and working
- Python 3.9+

## Install
```bash
pip install -r requirements.txt
