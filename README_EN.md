# kindle-ios-rescue

> **Offline, lossless USB rescue tool for Kindle iOS library catalogs, highlights, personal notes, and full book text.**
>
> Zero OCR · Bypasses the 10% publisher clipping limit · No jailbreak required · Works completely offline (ideal after regional Kindle shutdowns such as Amazon China).

[中文文档 (README.md)](./README.md)

---

## Why This Tool?

Exporting your reading data from the Kindle iOS app directly hits three major roadblocks:

1. **10% Publisher Clipping Limit**: Kindle's built-in "Export Notebook" truncates highlights once a book reaches its publisher clipping cap (typically ~10%).
2. **Personal Document (PDOC / MOBI7) Placeholders**: Sideloaded or Send-to-Kindle books often show *"Tap to view highlight in book"* in the Notebook view and export **empty** highlight text in HTML.
3. **Offsets-Only SQLite Databases**: iOS backups contain Kindle's SQLite databases (`BookData.sqlite`, `AnnotationStorage`), but modern KFX/MOBI7 books usually store only character/byte offsets (`ZRAWSTART` / `ZRAWEND`) rather than excerpt text—and Kindle excludes book binaries (`Library/eBooks/`) from iOS backups.

**`kindle-ios-rescue`** solves all three with a lossless, local USB pipeline:

| Feature | Kindle App Export | Screenshot + OCR | **kindle-ios-rescue** |
| :--- | :---: | :---: | :---: |
| Bypasses 10% clipping limit | ❌ Truncated | ✅ | ✅ **100% complete** |
| Text accuracy | 100% | ~95% | ✅ **100% exact Unicode (zero OCR)** |
| Works 100% offline over USB | Partial (email) | ✅ | ✅ **Fully local & offline** |
| Handles PDOC / MOBI7 placeholders | ❌ Empty | Manual | ✅ **Auto-flip + exact byte-offset slicing** |
| Exports full catalog & collections | ❌ | ❌ | ✅ **CSV + Markdown** |
| Exports lossless full book text | ❌ | Slow | ✅ **Via XCUITest `pageDetails`** |
| Jailbreak required | No | No | **No** |

---

## Requirements

- **macOS** (13+, Apple Silicon or Intel)
- **Python 3.10+** ([`uv`](https://docs.astral.sh/uv/) recommended)
- **iPhone / iPad** connected via USB ("Trust This Computer" accepted)
- **Developer Mode enabled on iPhone** (for `dump-notebook`, `dump-pages`, `auto`):
  `Settings` → `Privacy & Security` → `Developer Mode`
- **Xcode** (only required for `auto` and `dump-pages`; **not required** for `backup`, `export-db`, or manual `dump-notebook`). Any **free Apple ID** signed into `Xcode → Settings → Accounts` is sufficient.

---

## Installation

```bash
git clone https://github.com/yan-istart/kindle-ios-rescue.git
cd kindle-ios-rescue

# Using uv (recommended)
uv sync
uv run kindle-ios-rescue --help

# Or standard pip
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
kindle-ios-rescue --help
```

---

## Quick Start

### 0. Verify Device & Environment

```bash
kindle-ios-rescue doctor
```

### 1. Kindle-Only Filtered USB Backup & Unpack

Backs up **only** `com.amazon.Lassen` (Kindle sandbox & App Group), skipping photos and all other apps:

```bash
kindle-ios-rescue backup --out ./kindle_export
```

### 2. Export Full Library Catalog, Collections & Database Notes

```bash
kindle-ios-rescue export-db --out ./kindle_export
```

Outputs `books_catalog.csv`, `books_catalog.md`, `notes_all.csv`, `notes_all.json`, and per-book Markdown files under `notes/`.

### 3. Extract 100% Lossless Highlight Text

#### Option A: Fully Unattended Batch Mode (requires Xcode)

```bash
kindle-ios-rescue auto --out ./kindle_export --team-id YOUR_TEAM_ID --bundle-id com.yourname.kindlegrab
```

Automatically finds all locally downloaded books with missing highlight text, searches each book in Kindle, opens it by exact `A:<ASIN>`, opens its Notebook, dumps 100% lossless highlights via iOS `AccessibilityAudit`, and automatically jumps to PDOC pages when placeholders are detected. Safe to `Ctrl+C` and resume anytime.

#### Option B: Single-Book Lossless Notebook Dump (No Xcode Needed)

Open any book's **Notebook** view on your iPhone, then run:

```bash
kindle-ios-rescue dump-notebook --book "Book Title" --asin "B0XXXXXXXX" --out ./kindle_export
```

Supports `--merge` and `--reverse` for resuming if a long `UICollectionView` wraps early.

#### Option C: PDOC / Full Book Auto-Page-Flip + Byte-Offset Slicing

Open the book at its starting reading page on your iPhone, then run:

```bash
kindle-ios-rescue dump-pages --book "Book Title" --asin "YOUR_ASIN" --out ./kindle_export
```

Auto-swipes through the book, reads lossless `pageDetails` text & UTF-8 byte offsets, and produces:
- `notes_full_markdown/<Title>__<ASIN>.md` (exact character-level sliced highlights)
- `books_text/<Title>__<ASIN>.md` (reconstructed lossless plain text of the book)

---

## Support

If this tool helped you, you are welcome to buy me a coffee. Donations are voluntary and do not affect usage or issue support.

<table>
  <tr>
    <th align="center">微信</th>
    <th align="center">支付宝</th>
  </tr>
  <tr>
    <td align="center"><img src="./docs/sponsor/wechat.png" alt="微信" width="180" /></td>
    <td align="center"><img src="./docs/sponsor/alipay.png" alt="支付宝" width="180" /></td>
  </tr>
</table>

- QQ: 410561938
- Email: 410561938@qq.com
- Please file usage questions in [Issues](https://github.com/yan-istart/kindle-ios-rescue/issues)
- Details: [SUPPORT.md](./SUPPORT.md)

---

## Disclaimer & License

This project is intended solely for **personal offline backup and migration** of your own reading notes, library metadata, and personal documents. Respect copyright laws and do not redistribute copyrighted book text. Not affiliated with Amazon or Kindle.

Licensed under the [MIT License](./LICENSE).
