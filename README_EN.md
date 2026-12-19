# kindle-ios-rescue

Export the **library catalog, highlights, personal notes, and book text** from the Kindle iOS app to your Mac over USB. Use it when:

- Amazon China Kindle services have shut down and you need a local copy
- Kindle's built-in notebook export is cut off by the publisher **10% clipping limit**
- Personal documents show placeholders instead of highlight text

This tool needs macOS and an iPhone or iPad connected over USB. It does not run on Windows or Linux.

Zero OCR · No jailbreak · Fully offline · Does not modify Kindle data on the phone

[中文文档 (README.md)](./README.md)

## Choose the result you want

| Goal | Minimum commands | Developer Mode | Xcode |
| --- | --- | :---: | :---: |
| Full catalog, collections, highlight positions | `backup` → `export-db` | No | No |
| Complete highlight text for one book | After the two steps above, open that book's notebook on the phone, then run `dump-notebook` | Yes | No |
| Complete highlights for every downloaded book | `backup` → `export-db` → `auto` | Yes | Yes |
| Personal-document highlights, or full book text | Open the book, then run `dump-pages` | Yes | Yes |

First success: `./kindle_export/books_catalog.md` lists your books. Completed highlight text is written to `notes_full_markdown/`.

## Output files

The default export folder is `./kindle_export/`:

- `books_catalog.csv` / `books_catalog.md`: titles, authors, collections, purchase dates, highlight counts
- `notes_all.csv` / `notes_all.json`: every highlight, note, and bookmark
- `notes/*.md`: notes whose text is already stored in the local database
- `notes_full_markdown/*.md`: completed highlight text
- `books_text/*.md`: full book plain text (`dump-pages` only)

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

If `uv` is not installed yet:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

Open a new terminal and confirm `uv --version` prints a version.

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

The commands below assume `kindle-ios-rescue` is on your `PATH`. With `uv`, prefix them with `uv run`.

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

## Command summary

| Command | Purpose | Needs Xcode |
| --- | --- | :---: |
| `doctor` | Check USB device, Developer Mode, Xcode, and signing Team ID | No |
| `backup --out DIR` | Back up only the Kindle sandbox and unpack it | No |
| `export-db --out DIR` | Export catalog, collections, and notes already stored in SQLite | No |
| `dump-notebook --book TITLE --out DIR` | Capture the notebook currently open on the phone | No |
| `auto --out DIR` | Unattended batch capture for downloaded books missing highlight text | Yes |
| `dump-pages --book TITLE --asin ASIN --out DIR` | Auto-flip pages to export personal-document highlights and full book text | Yes |
| `slice --book TITLE --asin ASIN --logs LOGS... --out DIR` | Rebuild highlight Markdown from previously captured page logs | No |
| `import-html --html-dir DIR --out DIR` | Convert Kindle App HTML notebook exports to Markdown | No |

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

## FAQ

- **Why are `.azw` / `.kfx` book files missing from the backup?** Kindle excludes book binaries from iOS backups. This tool reads on-screen `pageDetails` text instead.
- **`No signing certificate` or Bundle ID conflict:** sign into Xcode with a free Apple ID, run `doctor` to get the Team ID, then pass a unique `--bundle-id` and `--team-id`.
- **Which books cannot export body text offline?** Books that exist only in the cloud and were never downloaded, plus image-only PDF / comics with no text layer.
- **Does this change Kindle data on the phone?** No. Backup and notebook capture are read-only; page capture only searches, opens, and swipes.
- **`doctor` cannot find the iPhone:** unlock the phone, accept Trust This Computer, and retry. If it still fails, try another cable or USB port.
- **Encrypted local backups are enabled in Finder:** turn that option off temporarily, run `backup`, then restore the setting if you want.
- **`dump-notebook` captures nothing:** enable Developer Mode and leave Kindle on that book's Notebook page. `--asin` is optional and mainly used in the output filename; look it up in `books_catalog.md`.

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
