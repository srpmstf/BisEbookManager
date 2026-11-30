# Bis Ebook Manager

A desktop e-book manager that automatically scans folders for PDF and EPUB files and helps you organize them in your personal library.

*Türkçe: [README.md](README.md)*

## Features

- Automatic import of PDF and EPUB files by scanning folders
- Automatic extraction of metadata and cover images
- Categories (with subcategories), tags, ratings and reading status
- Favorites and personal notes
- Shelf (cover grid) and detailed list views
- Full-text search and search inside books
- Built-in reader (PDF and EPUB) and opening with the default application
- APA 7 reference and in-text citation generation
- CSV and JSON import and export
- Dark / light theme and Turkish / English interface
- Command-line support (`--scan`, `--list`, `--export`)

## Installation

Python 3.10 or later is required.

```
pip install -r requirements.txt
```

## Usage

To start the graphical interface:

```
python bis_ebook_manager_v1.0.0.38.py
```

To use the command line:

```
python bis_ebook_manager_v1.0.0.38.py --scan "C:\Books" --list
python bis_ebook_manager_v1.0.0.38.py --export library.csv
```

## Data Location

On Windows, the library database (`library.db`), covers and settings are stored in `%APPDATA%\BisEbookManager`. The program does not write these files into its installation folder.

## Dependencies

- [Pillow](https://python-pillow.org/): cover images (HPND license)
- [PyMuPDF](https://pymupdf.readthedocs.io/): PDF reading and cover extraction (AGPL-3.0)
- [pypdf](https://pypdf.readthedocs.io/): PDF metadata fallback (BSD)

PyMuPDF is licensed under AGPL-3.0. Distributing this program under GPL-3.0 is compatible with those terms.

## Update Server

On startup, the program reads update and announcement information from `UPDATE_VERSION_URL`. If you distribute your own version, replace this address with your own server.

## License

This program is licensed under the [GNU General Public License v3](LICENSE) (GPL-3.0). You may use, study, modify and distribute it freely. However, derivative works you distribute must also be licensed under GPL-3.0 and provide their source code.