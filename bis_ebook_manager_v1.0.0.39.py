#!/usr/bin/env python3
# Bis Ebook Manager
# Copyright (C) 2026  Mustafa SARP
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.


"""
Bis Ebook Manager E-Kitap Kütüphanesi (PDF & EPUB)
=========================================================
Özellikler:
- Klasörleri özyinelemeli tarayarak .pdf ve .epub dosyalarını otomatik bulur.
- EPUB (OPF/XML) ve PDF meta verilerini (başlık, yazar, yayınevi, yıl, dil, sayfa, özet) ve kapaklarını çıkarır.
- SQLite veritabanında kalıcı kütüphane tutar (etiketler, 1-5 yıldız puan, okuma durumu, favoriler, notlar).
- Raf Sistemi tarzı arayüz:
  - Sol panel: Format, Okuma Durumu, Yazarlar ve Etiketler filtre ağacı
  - Orta panel: Kapak Rafı (Grid) ve Detaylı Liste (Tablo) görünümleri, anlık arama ve sıralama
  - Sağ panel: Kitap kapağı, meta veri düzenleyici, yıldız puanlama ve hızlı işlemler
- Dahili Hızlı Okuyucu (PDF sayfa önizleme / metin okuma ve EPUB bölüm okuyucu) + varsayılan uygulama ile açma.
- Koyu / Açık tema desteği, CSV / JSON dışa aktarma, eksik dosya temizleme ve CLI modu.

Çalıştırma:
    python bis_ebook_manager_v1.0.0.39.py
    python bis_ebook_manager_v1.0.0.39.py --scan /kitaplar/klasoru --list
"""

from __future__ import annotations

import argparse
import csv
import ctypes
import hashlib
import html
import json
import os
import platform
import posixpath
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import urllib.request
import unicodedata
import webbrowser
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, asdict
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

# Opsiyonel kütüphaneler (yoksa uygulama yine de çalışır)
try:
    from PIL import Image, ImageDraw
    HAS_PIL = True
except ImportError:
    HAS_PIL = False
    Image = ImageDraw = None  # type: ignore

try:
    from PIL import ImageTk
    HAS_IMAGETK = True
except ImportError:
    HAS_IMAGETK = False
    ImageTk = None  # type: ignore

# Ağır PDF kütüphaneleri açılışı yavaşlatmamak için yalnızca gerektiğinde yüklenir (lazy import)
_PDF_BACKENDS_LOADED = False
HAS_FITZ = False
HAS_PDFIUM = False
HAS_PYPDF = False
fitz = None  # type: ignore
pdfium = None  # type: ignore
PdfReader = None  # type: ignore


def _ensure_pdf_backends() -> None:
    global _PDF_BACKENDS_LOADED, HAS_FITZ, HAS_PDFIUM, HAS_PYPDF, fitz, pdfium, PdfReader
    if _PDF_BACKENDS_LOADED:
        return
    _PDF_BACKENDS_LOADED = True
    try:
        import pymupdf as _fitz  # type: ignore
        fitz = _fitz
        HAS_FITZ = True
    except ImportError:
        try:
            import fitz as _fitz  # type: ignore
            fitz = _fitz
            HAS_FITZ = True
        except ImportError:
            HAS_FITZ = False

    if not HAS_FITZ:
        try:
            import pypdfium2 as _pdfium  # type: ignore
            pdfium = _pdfium
            HAS_PDFIUM = True
        except ImportError:
            HAS_PDFIUM = False

    try:
        from pypdf import PdfReader as _PdfReader  # type: ignore
        PdfReader = _PdfReader
        HAS_PYPDF = True
    except ImportError:
        HAS_PYPDF = False


APP_NAME = "Bis Ebook Manager - Okumuyorsan tartışmayalım"
APP_VERSION = "1.0.0.39"
UPDATE_VERSION_URL = "https://www.mustafasarp.com.tr/bisebookmanager/version.json"
MS_STORE_ID = "9P0SDV74JLBW"
MS_STORE_URI = f"ms-windows-store://pdp/?productid={MS_STORE_ID}"
MS_STORE_WEB_URL = "https://apps.microsoft.com/detail/9p0sdv74jlbw?hl=tr-TR&gl=TR"
SUPPORTED_EXTS = {".pdf", ".epub"}
READING_STATUSES = ["Okunacak", "Okunuyor", "Okundu"]
PUB_TYPES = [
    "Kitap",
    "Kitap Bölümü",
    "Makale",
    "Ansiklopedi / Sözlük Maddesi",
    "Tez",
    "Bildiri",
    "Rapor",
    "Web Sayfası",
]
PUB_TYPE_ICONS: Dict[str, str] = {
    "Kitap": "📘",
    "Kitap Bölümü": "📖",
    "Makale": "📄",
    "Ansiklopedi / Sözlük Maddesi": "📚",
    "Tez": "🎓",
    "Bildiri": "🎤",
    "Rapor": "📊",
    "Web Sayfası": "🌐",
}
PUB_TYPE_DISPLAY: Dict[str, Dict[str, str]] = {
    "tr": {
        "Kitap": "Kitap",
        "Kitap Bölümü": "Kitap Bölümü",
        "Makale": "Makale",
        "Ansiklopedi / Sözlük Maddesi": "Ansiklopedi / Sözlük Maddesi",
        "Tez": "Tez (Yüksek Lisans / Doktora)",
        "Bildiri": "Bildiri (Konferans)",
        "Rapor": "Rapor",
        "Web Sayfası": "Web Sayfası / Çevrimiçi Belge",
    },
    "en": {
        "Kitap": "Book",
        "Kitap Bölümü": "Book Chapter",
        "Makale": "Journal Article",
        "Ansiklopedi / Sözlük Maddesi": "Encyclopedia / Dictionary Entry",
        "Tez": "Thesis / Dissertation",
        "Bildiri": "Conference Paper",
        "Rapor": "Report",
        "Web Sayfası": "Web Page / Online Document",
    },
}
CATEGORY_SEP = " / "


def normalize_category_path(path: str) -> str:
    parts = [p.strip() for p in path.split("/") if p.strip()]
    return CATEGORY_SEP.join(parts)

MULTI_CAT_SEP = "; "


def parse_categories(raw: str) -> List[str]:
    """Noktalı virgülle ayrılmış çoklu kategorileri temiz listeye çevirir."""
    if not raw:
        return []
    seen = set()
    result: List[str] = []
    for chunk in raw.split(";"):
        norm = normalize_category_path(chunk)
        if norm and norm not in seen:
            seen.add(norm)
            result.append(norm)
    return result


def format_categories(cats: List[str]) -> str:
    """Kategori listesini tek metin olarak birleştirir."""
    seen = set()
    cleaned: List[str] = []
    for c in cats:
        norm = normalize_category_path(c)
        if norm and norm not in seen:
            seen.add(norm)
            cleaned.append(norm)
    return MULTI_CAT_SEP.join(cleaned)


def get_app_dir() -> Path:
    """Uygulamanın (.exe veya .py) bulunduğu kendi klasörünü döndürür (tam portable mod)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


APP_DIR = get_app_dir()


def is_ms_store_install() -> bool:
    """Uygulama Microsoft Store (MSIX) paketi olarak kurulduysa True döndürür."""
    if platform.system() != "Windows":
        return False
    try:
        if "windowsapps" in str(Path(sys.executable).resolve()).lower():
            return True
    except Exception:
        pass
    try:
        length = ctypes.c_uint32(0)
        rc = ctypes.windll.kernel32.GetCurrentPackageFullName(ctypes.byref(length), None)
        # 0 = ERROR_SUCCESS, 122 = ERROR_INSUFFICIENT_BUFFER (MSIX paket kimliği mevcut)
        if rc in (0, 122):
            return True
    except Exception:
        pass
    return False


def open_microsoft_store() -> None:
    """Microsoft Store uygulamasında Bis Ebook Manager sayfasını açar; açılmazsa web sayfasına düşer."""
    if platform.system() == "Windows":
        try:
            os.startfile(MS_STORE_URI)  # type: ignore[attr-defined]
            return
        except Exception:
            pass
    webbrowser.open(MS_STORE_WEB_URL)


def get_data_dir() -> Path:
    """Kullanıcıya ait veri klasörü (APPDATA altı). Yazılamazsa ev klasörüne düşer."""
    candidates = [
        Path(os.environ.get("APPDATA") or Path.home()) / "BisEbookManager",
        Path.home() / "BisEbookManager",
    ]
    for cand in candidates:
        try:
            cand.mkdir(parents=True, exist_ok=True)
            test = cand / ".write_test"
            test.write_text("ok", encoding="utf-8")
            test.unlink(missing_ok=True)
            return cand
        except Exception:
            continue
    return APP_DIR


DATA_DIR = get_data_dir()
DEFAULT_DB_PATH = DATA_DIR / "library.db"
DEFAULT_COVERS_DIR = DATA_DIR / "covers"
CONFIG_PATH = DATA_DIR / "config.json"


def migrate_legacy_data(app_dir: Path, data_dir: Path) -> None:
    """Eski sürümün exe yanındaki library.db, covers ve config.json dosyalarını bir kez kopyalar."""
    try:
        if app_dir.resolve() == data_dir.resolve():
            return
        legacy_db = app_dir / "library.db"
        new_db = data_dir / "library.db"
        if legacy_db.exists() and not new_db.exists():
            shutil.copy2(legacy_db, new_db)
            legacy_covers = app_dir / "covers"
            if legacy_covers.exists():
                new_covers = data_dir / "covers"
                new_covers.mkdir(parents=True, exist_ok=True)
                for item in legacy_covers.iterdir():
                    if item.is_file() and not (new_covers / item.name).exists():
                        shutil.copy2(item, new_covers / item.name)
        legacy_cfg = app_dir / "config.json"
        new_cfg = data_dir / "config.json"
        if legacy_cfg.exists() and not new_cfg.exists():
            cfg = json.loads(legacy_cfg.read_text(encoding="utf-8"))
            cfg.pop("db_path", None)
            new_cfg.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


migrate_legacy_data(APP_DIR, DATA_DIR)


def covers_dir_for_db(db_path: Path) -> Path:
    """Seçilen veritabanı dosyasının yanındaki kapak klasörünü döndürür."""
    return Path(db_path).resolve().parent / "covers"


def _swap_windows_drive(path_str: str, anchor_path: Path) -> Optional[Path]:
    r"""Windows sürücü harfi değiştiğinde (örn. E:\ -> F:\) yolu yeni sürücü harfine uyarlar."""
    m = re.match(r"^([A-Za-z]):[\\/](.*)$", path_str.strip())
    if not m:
        return None
    anchor_str = str(anchor_path.resolve())
    m_anc = re.match(r"^([A-Za-z]):[\\/]", anchor_str)
    if not m_anc:
        return None
    target_drive = m_anc.group(1)
    if target_drive.lower() == m.group(1).lower():
        return None
    rest = m.group(2).replace("\\", os.sep).replace("/", os.sep)
    return Path(f"{target_drive}:{os.sep}{rest}")


def resolve_portable_path(stored_path: str, base_path: Path = DEFAULT_DB_PATH) -> Path:
    """Kayıtlı dosya veya klasör yolunu sürücü harfinden bağımsız olarak çözümler."""
    raw = (stored_path or "").strip()
    if not raw:
        return Path("")
    p_orig = Path(raw)
    if p_orig.exists():
        return p_orig

    base_dir = Path(base_path).resolve().parent if Path(base_path).suffix else Path(base_path).resolve()

    # Göreceli yol ise base_dir üzerinden çöz
    if not p_orig.is_absolute():
        cand = (base_dir / p_orig).resolve()
        if cand.exists():
            return cand

    # Harici disk sürücü harfi değiştiyse (E:\ -> F:\) aktif veritabanı veya uygulama sürücüsünde ara
    for anchor in (base_dir, APP_DIR):
        swapped = _swap_windows_drive(raw, anchor)
        if swapped is not None and swapped.exists():
            return swapped

    return p_orig


def load_saved_db_path(config_path: Path = CONFIG_PATH) -> Path:
    """Kayıtlı veritabanı konumunu okur; yoksa varsayılanı döndürür."""
    try:
        if config_path.exists():
            data = json.loads(config_path.read_text(encoding="utf-8"))
            saved = data.get("db_path")
            if saved:
                return resolve_portable_path(str(saved), APP_DIR)
    except Exception:
        pass
    return DEFAULT_DB_PATH


def save_db_path(db_path: Path, config_path: Path = CONFIG_PATH) -> None:
    """Seçilen veritabanı konumunu yapılandırma dosyasına kaydeder."""
    config_path.parent.mkdir(parents=True, exist_ok=True)
    data: Dict[str, Any] = {}
    if config_path.exists():
        try:
            data = json.loads(config_path.read_text(encoding="utf-8"))
        except Exception:
            data = {}
    data["db_path"] = str(Path(db_path).resolve())
    config_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def load_saved_lang(config_path: Path = CONFIG_PATH) -> str:
    """Kayıtlı arayüz dilini ('tr' veya 'en') okur."""
    try:
        if config_path.exists():
            data = json.loads(config_path.read_text(encoding="utf-8"))
            lang = str(data.get("lang", "tr")).lower()
            if lang in ("tr", "en"):
                return lang
    except Exception:
        pass
    return "tr"


def save_lang(lang: str, config_path: Path = CONFIG_PATH) -> None:
    """Seçilen arayüz dilini yapılandırma dosyasına kaydeder."""
    config_path.parent.mkdir(parents=True, exist_ok=True)
    data: Dict[str, Any] = {}
    if config_path.exists():
        try:
            data = json.loads(config_path.read_text(encoding="utf-8"))
        except Exception:
            data = {}
    data["lang"] = lang if lang in ("tr", "en") else "tr"
    config_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def load_saved_theme(config_path: Path = CONFIG_PATH) -> str:
    """Kayıtlı temayı ('dark' veya 'light') okur."""
    try:
        if config_path.exists():
            data = json.loads(config_path.read_text(encoding="utf-8"))
            th = str(data.get("theme", "dark")).lower()
            if th in ("dark", "light"):
                return th
    except Exception:
        pass
    return "dark"


def save_theme(theme_name: str, config_path: Path = CONFIG_PATH) -> None:
    """Seçilen temayı yapılandırma dosyasına kaydeder."""
    config_path.parent.mkdir(parents=True, exist_ok=True)
    data: Dict[str, Any] = {}
    if config_path.exists():
        try:
            data = json.loads(config_path.read_text(encoding="utf-8"))
        except Exception:
            data = {}
    data["theme"] = theme_name if theme_name in ("dark", "light") else "dark"
    config_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def parse_version(ver: str) -> Tuple[int, ...]:
    """'1.0.0.33' -> (1, 0, 0, 33) sayısal sürüm demetine çevirir."""
    nums = [int(x) for x in re.findall(r"\d+", str(ver or ""))]
    return tuple(nums) if nums else (0,)


def is_newer_version(remote_ver: str, local_ver: str = APP_VERSION) -> bool:
    """Sunucudaki sürüm yerel sürümden büyükse True döndürür."""
    r = list(parse_version(remote_ver))
    l = list(parse_version(local_ver))
    max_len = max(len(r), len(l))
    r.extend([0] * (max_len - len(r)))
    l.extend([0] * (max_len - len(l)))
    return tuple(r) > tuple(l)


def load_read_announcements(config_path: Path = CONFIG_PATH) -> set:
    """Okunmuş duyuru ID'lerini config.json dosyasından okur."""
    try:
        if config_path.exists():
            data = json.loads(config_path.read_text(encoding="utf-8"))
            items = data.get("read_announcements", [])
            if isinstance(items, list):
                return {str(x) for x in items}
    except Exception:
        pass
    return set()


def save_read_announcements(read_ids: set, config_path: Path = CONFIG_PATH) -> None:
    """Okunmuş duyuru ID'lerini config.json dosyasına kaydeder."""
    config_path.parent.mkdir(parents=True, exist_ok=True)
    data: Dict[str, Any] = {}
    if config_path.exists():
        try:
            data = json.loads(config_path.read_text(encoding="utf-8"))
        except Exception:
            data = {}
    data["read_announcements"] = sorted(str(x) for x in read_ids)
    config_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def fetch_update_manifest(url: str = UPDATE_VERSION_URL, timeout: int = 6) -> Optional[Dict[str, Any]]:
    """version.json dosyasını okur. Kurulum türüne göre (Store / portable) uygun sürümü seçer."""
    try:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": f"BisEbookManager/{APP_VERSION}", "Cache-Control": "no-cache"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="ignore")
        raw = raw.lstrip("\ufeff")
        data = json.loads(raw)
        if not isinstance(data, dict):
            return None

        anns: List[Dict[str, str]] = []
        raw_anns = data.get("announcements")
        if isinstance(raw_anns, list):
            for idx, item in enumerate(raw_anns):
                if isinstance(item, dict):
                    aid = str(item.get("id") or f"ann-{idx}").strip()
                    anns.append({
                        "id": aid,
                        "date": str(item.get("date", "")).strip(),
                        "title": str(item.get("title", "")).strip(),
                        "title_en": str(item.get("title_en", "")).strip(),
                        "message": str(item.get("message", "")).strip(),
                        "message_en": str(item.get("message_en", "")).strip(),
                    })

        store_ver = str(data.get("store_version") or "").strip()
        portable_ver = str(data.get("portable_version") or data.get("version") or "").strip()
        portable_url = str(data.get("portable_url") or data.get("url") or "").strip()
        sha256 = str(data.get("portable_sha256") or "").strip().lower()

        in_store = is_ms_store_install()
        channel_ver = store_ver if in_store else portable_ver

        return {
            "version": channel_ver,
            "url": "" if in_store else portable_url,
            "sha256": sha256,
            "store_version": store_ver,
            "portable_version": portable_ver,
            "notes": str(data.get("notes", "")).strip(),
            "notes_en": str(data.get("notes_en", "")).strip(),
            "announcements": anns,
        }
    except Exception:
        pass
    return None


def migrate_database(old_db_path: Path, new_db_path: Path) -> None:
    """Mevcut veritabanını ve kapak görsellerini yeni konuma kopyalar."""
    old_db = Path(old_db_path).resolve()
    new_db = Path(new_db_path).resolve()
    new_db.parent.mkdir(parents=True, exist_ok=True)

    if old_db.exists() and old_db != new_db:
        shutil.copy2(old_db, new_db)

    old_covers = covers_dir_for_db(old_db)
    new_covers = covers_dir_for_db(new_db)
    if old_covers.exists() and old_covers != new_covers:
        new_covers.mkdir(parents=True, exist_ok=True)
        for item in old_covers.iterdir():
            if item.is_file():
                shutil.copy2(item, new_covers / item.name)

    if new_db.exists():
        with sqlite3.connect(str(new_db)) as conn:
            rows = conn.execute("SELECT id, cover_path FROM books WHERE cover_path != ''").fetchall()
            for book_id, cpath in rows:
                cname = Path(cpath).name
                candidate = new_covers / cname
                if candidate.exists():
                    conn.execute(
                        "UPDATE books SET cover_path = ? WHERE id = ?",
                        (str(candidate), book_id),
                    )


_AR_DIACRITICS_RE = re.compile(
    r"[\u0610-\u061A\u064B-\u065F\u0670\u06D6-\u06ED\u0640\u200B-\u200F\u202A-\u202E\uFEFF]"
)
_AR_SCRIPT_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]")
_TR_FA_AR_TABLE = str.maketrans(
    {
        # Türkçe büyük harfler
        "I": "ı", "İ": "i", "Ç": "ç", "Ğ": "ğ", "Ö": "ö", "Ş": "ş", "Ü": "ü",
        # Farsça / Arapça harf eşleştirme
        "\u0643": "\u06A9",  # ك -> ک
        "\u064A": "\u06CC",  # ي -> ی
        "\u0649": "\u06CC",  # ى -> ی
        "\u0626": "\u06CC",  # ئ -> ی
        "\u0622": "\u0627",  # آ -> ا
        "\u0623": "\u0627",  # أ -> ا
        "\u0625": "\u0627",  # إ -> ا
        "\u0671": "\u0627",  # ٱ -> ا
        "\u0624": "\u0648",  # مؤ -> و
        "\u0629": "\u0647",  # ة -> ه
        "\u06C0": "\u0647",  # ۀ -> ه
        "\u06C1": "\u0647",  # ہ -> ه
        # Farsça ve Arapça rakamlar -> 0-9
        "۰": "0", "۱": "1", "۲": "2", "۳": "3", "۴": "4",
        "۵": "5", "۶": "6", "۷": "7", "۸": "8", "۹": "9",
        "٠": "0", "١": "1", "٢": "2", "٣": "3", "٤": "4",
        "٥": "5", "٦": "6", "٧": "7", "٨": "8", "٩": "9",
    }
)


def normalize_tr(text: str) -> str:
    """Türkçe, Farsça ve Arapça uyumlu arama normalizasyonu (NFKC, hareke, ك/ک, ي/ی, ZWNJ)."""
    if not text:
        return ""
    # PDF'lerdeki Arapça/Farsça Presentation Forms (FB50-FDFF, FE70-FEFF) karakterlerini standart harflere çevir
    s = unicodedata.normalize("NFKC", text)
    # ZWNJ (yarım boşluk) -> normal boşluk; hareke, tatweel ve görünmez yön işaretlerini temizle
    s = s.replace("\u200C", " ")
    s = _AR_DIACRITICS_RE.sub("", s)
    s = s.translate(_TR_FA_AR_TABLE).lower()
    s = re.sub(r"\s+", " ", s)
    return s


def format_size(size_bytes: int) -> str:
    """Bayt cinsinden dosya boyutunu okunabilir biçime çevirir."""
    if size_bytes < 1024:
        return f"{size_bytes} B"
    for unit in ("KB", "MB", "GB"):
        size_bytes_f = size_bytes / 1024.0
        if size_bytes_f < 1024.0 or unit == "GB":
            return f"{size_bytes_f:.1f} {unit}"
        size_bytes = int(size_bytes_f)
    return f"{size_bytes} B"


def strip_html(raw_html: str) -> str:
    """Basit HTML etiketlerini temizleyip okunabilir metne çevirir."""
    if not raw_html:
        return ""
    text = re.sub(r"(?is)<(script|style).*?>.*?</\1>", "", raw_html)
    text = re.sub(r"(?i)<br\s*/?>", "\n", text)
    text = re.sub(r"(?i)</(p|div|h[1-6]|li|tr)>", "\n\n", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def open_with_system(path: str) -> None:
    """Dosyayı veya klasörü işletim sisteminin varsayılan uygulamasıyla açar."""
    system = platform.system()
    if system == "Windows":
        os.startfile(path)  # type: ignore[attr-defined]
    elif system == "Darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])


def create_desktop_shortcut(shortcut_name: str = "Bis Ebook Manager") -> Path:
    """Masaüstüne (OneDrive Masaüstü dahil) 'Bis Ebook Manager' kısayolu oluşturur."""
    if platform.system() == "Windows":
        if getattr(sys, "frozen", False):
            target = str(Path(sys.executable).resolve())
            args = ""
            icon = target
        else:
            py_exe = Path(sys.executable).resolve()
            pyw = py_exe.with_name("pythonw.exe")
            target = str(pyw if pyw.exists() else py_exe)
            args = f'"{Path(__file__).resolve()}"'
            icon = target

        def _ps_esc(s: str) -> str:
            return s.replace("'", "''")

        ps_script = (
            "$desk = [Environment]::GetFolderPath('Desktop'); "
            f"$lnk = Join-Path $desk '{_ps_esc(shortcut_name)}.lnk'; "
            "$ws = New-Object -ComObject WScript.Shell; "
            "$sc = $ws.CreateShortcut($lnk); "
            f"$sc.TargetPath = '{_ps_esc(target)}'; "
            f"$sc.Arguments = '{_ps_esc(args)}'; "
            f"$sc.WorkingDirectory = '{_ps_esc(str(APP_DIR))}'; "
            f"$sc.IconLocation = '{_ps_esc(icon)},0'; "
            "$sc.Description = 'Bis Ebook Manager'; "
            "$sc.Save(); "
            "Write-Output $lnk"
        )
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_script],
            capture_output=True, text=True, check=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        out_path = proc.stdout.strip().splitlines()[-1].strip() if proc.stdout.strip() else ""
        return Path(out_path) if out_path else (Path.home() / "Desktop" / f"{shortcut_name}.lnk")

    # Linux / macOS yedeği
    desk = Path.home() / "Desktop"
    desk.mkdir(parents=True, exist_ok=True)
    desktop_file = desk / f"{shortcut_name}.desktop"
    exec_cmd = str(Path(sys.executable).resolve()) if getattr(sys, "frozen", False) else f'python3 "{Path(__file__).resolve()}"'
    desktop_file.write_text(
        f"[Desktop Entry]\nType=Application\nName={shortcut_name}\nExec={exec_cmd}\nTerminal=false\n",
        encoding="utf-8",
    )
    return desktop_file


# =============================================================================
# Veri Modeli
# =============================================================================

@dataclass
class Book:
    id: Optional[int] = None
    file_path: str = ""
    file_hash: str = ""
    fmt: str = ""  # PDF veya EPUB
    pub_type: str = "Kitap"
    title: str = ""
    author: str = "Bilinmeyen Yazar"
    translator: str = ""
    publisher: str = ""
    year: str = ""
    language: str = ""
    isbn: str = ""
    series: str = ""
    category: str = ""
    pages: int = 0
    file_size: int = 0
    description: str = ""
    tags: str = ""  # virgülle ayrılmış
    rating: int = 0  # 0-5
    status: str = "Okunacak"
    favorite: int = 0  # 0 veya 1
    notes: str = ""
    cover_path: str = ""
    added_at: str = ""

    def tag_list(self) -> List[str]:
        return [t.strip() for t in self.tags.split(",") if t.strip()]

    def category_list(self) -> List[str]:
        return parse_categories(self.category)


# =============================================================================
# Meta Veri ve Kapak Çıkarıcı (PDF & EPUB)
# =============================================================================

class MetadataExtractor:
    """PDF ve EPUB dosyalarından meta veri ve kapak görseli çıkarır."""

    def __init__(self, covers_dir: Path = DEFAULT_COVERS_DIR):
        self.covers_dir = covers_dir
        self.covers_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def compute_hash(file_path: Path, max_bytes: int = 1024 * 1024) -> str:
        """Hızlı parmak izi (ilk 1 MB + dosya boyutu) hesaplar."""
        h = hashlib.sha256()
        size = file_path.stat().st_size
        h.update(str(size).encode("utf-8"))
        with file_path.open("rb") as f:
            h.update(f.read(max_bytes))
        return h.hexdigest()[:24]

    def extract(self, file_path: Path) -> Book:
        ext = file_path.suffix.lower()
        stat = file_path.stat()
        fhash = self.compute_hash(file_path)

        book = Book(
            file_path=str(file_path.resolve()),
            file_hash=fhash,
            fmt=ext.lstrip(".").upper(),
            title=file_path.stem.replace("_", " ").strip(),
            author="Bilinmeyen Yazar",
            file_size=stat.st_size,
            added_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        )

        if ext == ".epub":
            self._extract_epub(file_path, book)
        elif ext == ".pdf":
            self._extract_pdf(file_path, book)

        if not book.title:
            book.title = file_path.stem
        if not book.author:
            book.author = "Bilinmeyen Yazar"

        return book

    # --- EPUB (Standart kütüphane zipfile + XML, ek paket gerekmez) ---
    def _extract_epub(self, file_path: Path, book: Book) -> None:
        try:
            with zipfile.ZipFile(file_path, "r") as zf:
                opf_path = self._find_opf_path(zf)
                if not opf_path:
                    return
                opf_data = zf.read(opf_path)
                root = ET.fromstring(opf_data)
                ns = {
                    "opf": "http://www.idpf.org/2007/opf",
                    "dc": "http://purl.org/dc/elements/1.1/",
                }

                def get_dc(tag: str) -> str:
                    el = root.find(f".//dc:{tag}", ns)
                    if el is not None and el.text:
                        return el.text.strip()
                    # Namespace'siz yedek arama
                    for elem in root.iter():
                        if elem.tag.lower().endswith(f"}}{tag}") or elem.tag.lower() == tag:
                            if elem.text and elem.text.strip():
                                return elem.text.strip()
                    return ""

                title = get_dc("title")
                if title:
                    book.title = title

                authors = []
                for elem in root.iter():
                    if elem.tag.lower().endswith("}creator") or elem.tag.lower() == "creator":
                        if elem.text and elem.text.strip():
                            authors.append(elem.text.strip())
                if authors:
                    book.author = ", ".join(dict.fromkeys(authors))

                book.publisher = get_dc("publisher")
                date_str = get_dc("date")
                year_match = re.search(r"\b(1[5-9]\d{2}|20\d{2})\b", date_str)
                if year_match:
                    book.year = year_match.group(1)

                book.language = get_dc("language")
                desc = get_dc("description")
                if desc:
                    book.description = strip_html(desc)

                # ISBN
                for elem in root.iter():
                    if elem.tag.lower().endswith("}identifier") and elem.text:
                        txt = elem.text.strip()
                        if "isbn" in txt.lower() or re.fullmatch(r"[0-9Xx\-]{10,17}", txt):
                            book.isbn = txt.replace("urn:isbn:", "").strip()
                            break

                # Konular -> Etiketler
                subjects = []
                for elem in root.iter():
                    if elem.tag.lower().endswith("}subject") and elem.text and elem.text.strip():
                        subjects.append(elem.text.strip())
                if subjects:
                    book.tags = ", ".join(dict.fromkeys(subjects[:6]))

                # Bölüm sayısı (spine itemref sayısı)
                spine_items = [
                    el for el in root.iter()
                    if el.tag.lower().endswith("}itemref") or el.tag.lower() == "itemref"
                ]
                book.pages = len(spine_items)

                # Kapak çıkarma
                cover_bytes = self._extract_epub_cover_bytes(zf, root, opf_path)
                if cover_bytes:
                    cover_file = self.covers_dir / f"{book.file_hash}.jpg"
                    if self._save_cover_bytes(cover_bytes, cover_file):
                        book.cover_path = str(cover_file)
        except Exception:
            pass

    @staticmethod
    def _find_opf_path(zf: zipfile.ZipFile) -> Optional[str]:
        try:
            container = ET.fromstring(zf.read("META-INF/container.xml"))
            for elem in container.iter():
                if elem.tag.lower().endswith("rootfile"):
                    full_path = elem.attrib.get("full-path")
                    if full_path and full_path in zf.namelist():
                        return full_path
        except Exception:
            pass
        for name in zf.namelist():
            if name.lower().endswith(".opf"):
                return name
        return None

    @staticmethod
    def _extract_epub_cover_bytes(
        zf: zipfile.ZipFile, opf_root: ET.Element, opf_path: str
    ) -> Optional[bytes]:
        opf_dir = posixpath.dirname(opf_path)
        manifest_by_id: Dict[str, Tuple[str, str, str]] = {}
        cover_href: Optional[str] = None
        cover_id: Optional[str] = None

        for elem in opf_root.iter():
            tag = elem.tag.lower()
            if tag.endswith("}meta") or tag == "meta":
                if elem.attrib.get("name", "").lower() == "cover":
                    cover_id = elem.attrib.get("content")
            elif tag.endswith("}item") or tag == "item":
                item_id = elem.attrib.get("id", "")
                href = elem.attrib.get("href", "")
                media_type = elem.attrib.get("media-type", "")
                props = elem.attrib.get("properties", "")
                manifest_by_id[item_id] = (href, media_type, props)
                if "cover-image" in props.split() and media_type.startswith("image/"):
                    cover_href = href

        if not cover_href and cover_id and cover_id in manifest_by_id:
            href, media_type, _ = manifest_by_id[cover_id]
            if media_type.startswith("image/"):
                cover_href = href

        if not cover_href:
            for item_id, (href, media_type, _) in manifest_by_id.items():
                if media_type.startswith("image/") and (
                    "cover" in item_id.lower() or "cover" in href.lower()
                ):
                    cover_href = href
                    break

        if cover_href:
            full_href = posixpath.normpath(posixpath.join(opf_dir, cover_href)) if opf_dir else cover_href
            full_href = full_href.lstrip("/")
            if full_href in zf.namelist():
                return zf.read(full_href)
        return None

    # --- PDF (fitz -> pypdfium2 -> pypdf kademeli destek) ---
    def _extract_pdf(self, file_path: Path, book: Book) -> None:
        _ensure_pdf_backends()
        cover_file = self.covers_dir / f"{book.file_hash}.jpg"

        if HAS_FITZ:
            try:
                doc = fitz.open(str(file_path))
                meta = doc.metadata or {}
                if meta.get("title"):
                    book.title = meta["title"].strip()
                if meta.get("author"):
                    book.author = meta["author"].strip()
                if meta.get("subject"):
                    book.description = meta["subject"].strip()
                if meta.get("keywords"):
                    book.tags = meta["keywords"].strip()
                if meta.get("creationDate"):
                    m = re.search(r"(19|20)\d{2}", meta["creationDate"])
                    if m:
                        book.year = m.group(0)
                book.pages = len(doc)
                if len(doc) > 0:
                    page = doc[0]
                    pix = page.get_pixmap(matrix=fitz.Matrix(0.6, 0.6))
                    if HAS_PIL:
                        img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
                        img.thumbnail((320, 460))
                        img.save(cover_file, "JPEG", quality=85)
                        book.cover_path = str(cover_file)
                doc.close()
                return
            except Exception:
                pass

        if HAS_PYPDF:
            try:
                reader = PdfReader(str(file_path))
                meta = reader.metadata or {}
                title = getattr(meta, "title", None) or meta.get("/Title")
                author = getattr(meta, "author", None) or meta.get("/Author")
                subject = getattr(meta, "subject", None) or meta.get("/Subject")
                cdate = meta.get("/CreationDate", "")
                if title and str(title).strip():
                    book.title = str(title).strip()
                if author and str(author).strip():
                    book.author = str(author).strip()
                if subject and str(subject).strip():
                    book.description = str(subject).strip()
                if cdate:
                    m = re.search(r"(19|20)\d{2}", str(cdate))
                    if m:
                        book.year = m.group(0)
                book.pages = len(reader.pages)
            except Exception:
                pass

        if HAS_PDFIUM and HAS_PIL and not book.cover_path:
            try:
                pdf = pdfium.PdfDocument(str(file_path))
                if not book.pages:
                    book.pages = len(pdf)
                if len(pdf) > 0:
                    page = pdf[0]
                    bitmap = page.render(scale=0.6)
                    pil_img = bitmap.to_pil().convert("RGB")
                    pil_img.thumbnail((320, 460))
                    pil_img.save(cover_file, "JPEG", quality=85)
                    book.cover_path = str(cover_file)
                    page.close()
                pdf.close()
            except Exception:
                pass

    @staticmethod
    def _save_cover_bytes(raw: bytes, dest: Path) -> bool:
        try:
            if HAS_PIL:
                from io import BytesIO
                img = Image.open(BytesIO(raw)).convert("RGB")
                img.thumbnail((320, 460))
                img.save(dest, "JPEG", quality=85)
                return True
            dest.write_bytes(raw)
            return True
        except Exception:
            return False


# =============================================================================
# SQLite Kütüphane Veritabanı
# =============================================================================

class LibraryDB:
    """E-kitap kütüphanesi için SQLite veri erişim katmanı."""

    def __init__(self, db_path: Path = DEFAULT_DB_PATH):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS books (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    file_path TEXT UNIQUE NOT NULL,
                    file_hash TEXT,
                    fmt TEXT NOT NULL,
                    title TEXT NOT NULL,
                    author TEXT DEFAULT 'Bilinmeyen Yazar',
                    publisher TEXT DEFAULT '',
                    year TEXT DEFAULT '',
                    language TEXT DEFAULT '',
                    isbn TEXT DEFAULT '',
                    series TEXT DEFAULT '',
                    pages INTEGER DEFAULT 0,
                    file_size INTEGER DEFAULT 0,
                    description TEXT DEFAULT '',
                    tags TEXT DEFAULT '',
                    rating INTEGER DEFAULT 0,
                    status TEXT DEFAULT 'Okunacak',
                    favorite INTEGER DEFAULT 0,
                    notes TEXT DEFAULT '',
                    cover_path TEXT DEFAULT '',
                    added_at TEXT DEFAULT ''
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_books_fmt ON books(fmt)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_books_author ON books(author)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_books_status ON books(status)")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS watched_folders (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    folder_path TEXT UNIQUE NOT NULL,
                    added_at TEXT DEFAULT '',
                    last_scanned TEXT DEFAULT ''
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS categories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT UNIQUE NOT NULL
                )
                """
            )
            # Eski veritabanları için category sütununu otomatik ekle
            cols = {row["name"] for row in conn.execute("PRAGMA table_info(books)").fetchall()}
            if "category" not in cols:
                conn.execute("ALTER TABLE books ADD COLUMN category TEXT DEFAULT ''")
            if "translator" not in cols:
                conn.execute("ALTER TABLE books ADD COLUMN translator TEXT DEFAULT ''")
            if "pub_type" not in cols:
                conn.execute("ALTER TABLE books ADD COLUMN pub_type TEXT DEFAULT 'Kitap'")

    @staticmethod
    def _row_to_book(row: sqlite3.Row) -> Book:
        d = dict(row)
        d.setdefault("category", "")
        d.setdefault("translator", "")
        d.setdefault("pub_type", "Kitap")
        if not d["pub_type"]:
            d["pub_type"] = "Kitap"
        return Book(**d)

    def upsert_book(self, book: Book) -> Tuple[int, bool]:
        """Kitap yoksa ekler, dosya yolu zaten varsa atlar. (id, is_new) döndürür."""
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT id FROM books WHERE file_path = ?", (book.file_path,)
            ).fetchone()
            if existing:
                return int(existing["id"]), False
            # Sürücü harfi değişmiş aynı kitap varsa mükerrer ekleme, yolunu güncelle
            if book.file_hash:
                by_hash = conn.execute(
                    "SELECT id, file_path FROM books WHERE file_hash = ?", (book.file_hash,)
                ).fetchall()
                for row in by_hash:
                    if resolve_portable_path(row["file_path"], self.db_path).resolve() == Path(book.file_path).resolve():
                        conn.execute(
                            "UPDATE books SET file_path = ? WHERE id = ?",
                            (book.file_path, row["id"]),
                        )
                        return int(row["id"]), False
            cur = conn.execute(
                """
                INSERT INTO books (
                    file_path, file_hash, fmt, pub_type, title, author, translator, publisher, year,
                    language, isbn, series, category, pages, file_size, description,
                    tags, rating, status, favorite, notes, cover_path, added_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    book.file_path, book.file_hash, book.fmt, book.pub_type or 'Kitap', book.title,
                    book.author, book.translator, book.publisher, book.year, book.language,
                    book.isbn, book.series, book.category, book.pages, book.file_size,
                    book.description, book.tags, book.rating, book.status,
                    book.favorite, book.notes, book.cover_path, book.added_at,
                ),
            )
            return int(cur.lastrowid), True

    def update_book(self, book: Book) -> None:
        if book.id is None:
            return
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE books SET
                    pub_type=?, title=?, author=?, translator=?, publisher=?, year=?, language=?,
                    isbn=?, series=?, category=?, pages=?, description=?, tags=?,
                    rating=?, status=?, favorite=?, notes=?, cover_path=?
                WHERE id=?
                """,
                (
                    book.pub_type or 'Kitap', book.title, book.author, book.translator, book.publisher, book.year,
                    book.language, book.isbn, book.series, book.category, book.pages,
                    book.description, book.tags, book.rating, book.status,
                    book.favorite, book.notes, book.cover_path, book.id,
                ),
            )

    def _delete_unused_cover(self, conn: sqlite3.Connection, cover_path: str) -> None:
        """Başka hiçbir kitap tarafından kullanılmayan kapak dosyasını covers klasöründen siler."""
        if not cover_path:
            return
        try:
            cpath = Path(cover_path).resolve()
            covers_root = covers_dir_for_db(self.db_path).resolve()
            if cpath.parent != covers_root or not cpath.exists():
                return
            cnt = conn.execute(
                "SELECT COUNT(*) FROM books WHERE cover_path = ?", (cover_path,)
            ).fetchone()[0]
            if cnt == 0:
                cpath.unlink(missing_ok=True)
        except Exception:
            pass

    def cleanup_orphan_covers(self) -> int:
        """Veritabanında artık karşılığı olmayan sahipsiz kapak dosyalarını temizler."""
        covers_root = covers_dir_for_db(self.db_path).resolve()
        if not covers_root.exists():
            return 0
        with self._connect() as conn:
            used = {
                Path(r["cover_path"]).name
                for r in conn.execute("SELECT cover_path FROM books WHERE cover_path != ''").fetchall()
                if r["cover_path"]
            }
        deleted = 0
        for item in covers_root.iterdir():
            if item.is_file() and item.name not in used:
                try:
                    item.unlink()
                    deleted += 1
                except Exception:
                    pass
        return deleted

    def delete_book(self, book_id: int) -> None:
        with self._connect() as conn:
            row = conn.execute("SELECT cover_path FROM books WHERE id = ?", (book_id,)).fetchone()
            conn.execute("DELETE FROM books WHERE id = ?", (book_id,))
            if row and row["cover_path"]:
                self._delete_unused_cover(conn, row["cover_path"])

    def delete_books(self, book_ids: List[int]) -> int:
        """Birden fazla kitabı ve kullanılmayan kapaklarını toplu olarak kaldırır."""
        unique_ids = list(dict.fromkeys(int(i) for i in book_ids if i is not None))
        if not unique_ids:
            return 0
        deleted_covers: List[str] = []
        removed = 0
        with self._connect() as conn:
            for bid in unique_ids:
                row = conn.execute("SELECT cover_path FROM books WHERE id = ?", (bid,)).fetchone()
                if row:
                    conn.execute("DELETE FROM books WHERE id = ?", (bid,))
                    if row["cover_path"]:
                        deleted_covers.append(str(row["cover_path"]))
                    removed += 1
            for cp in deleted_covers:
                self._delete_unused_cover(conn, cp)
        return removed

    def get_book(self, book_id: int) -> Optional[Book]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone()
            return self._row_to_book(row) if row else None

    def list_books(
        self,
        search: str = "",
        fmt: Optional[str] = None,
        status: Optional[str] = None,
        author: Optional[str] = None,
        category: Optional[str] = None,
        tag: Optional[str] = None,
        favorite_only: bool = False,
        sort_by: str = "added_at",
        descending: bool = True,
    ) -> List[Book]:
        allowed_sort = {
            "title", "author", "fmt", "pages", "file_size",
            "rating", "year", "added_at", "status",
        }
        if sort_by not in allowed_sort:
            sort_by = "added_at"
        order = "DESC" if descending else "ASC"

        with self._connect() as conn:
            rows = conn.execute(f"SELECT * FROM books ORDER BY {sort_by} {order}").fetchall()

        books = [self._row_to_book(r) for r in rows]
        result: List[Book] = []
        q = normalize_tr(search.strip())

        for b in books:
            if fmt and b.fmt.upper() != fmt.upper():
                continue
            if status and b.status != status:
                continue
            if favorite_only and not b.favorite:
                continue
            if author and b.author != author:
                continue
            if category:
                cat_norm = normalize_category_path(category)
                b_cats = b.category_list()
                if not any(bc == cat_norm or bc.startswith(cat_norm + CATEGORY_SEP) for bc in b_cats):
                    continue
            if tag and tag not in b.tag_list():
                continue
            if q:
                haystack = normalize_tr(
                    " ".join([
                        b.pub_type, b.title, b.author, b.translator, b.publisher, b.series, b.category,
                        b.tags, b.description, b.notes, b.isbn, b.fmt, Path(b.file_path).name,
                    ])
                )
                if q not in haystack:
                    # Farsça yarım boşluk (می‌خواهم / میخواهم) farkı için boşluksuz yedek kontrol
                    q_compact = q.replace(" ", "")
                    if not (_AR_SCRIPT_RE.search(q) and q_compact and q_compact in haystack.replace(" ", "")):
                        continue
            result.append(b)
        return result

    def get_facets(self) -> Dict[str, Any]:
        """Sol kenar çubuğu için istatistik ve filtre özetlerini döndürür."""
        books = self.list_books()
        formats: Dict[str, int] = {"PDF": 0, "EPUB": 0}
        statuses: Dict[str, int] = {s: 0 for s in READING_STATUSES}
        authors: Dict[str, int] = {}
        categories: Dict[str, int] = {name: 0 for name in self.list_categories()}
        tags: Dict[str, int] = {}
        favorites = 0

        for b in books:
            formats[b.fmt] = formats.get(b.fmt, 0) + 1
            statuses[b.status] = statuses.get(b.status, 0) + 1
            if b.favorite:
                favorites += 1
            authors[b.author] = authors.get(b.author, 0) + 1
            ancestors = set()
            for bc in b.category_list():
                parts = bc.split(CATEGORY_SEP)
                for i in range(1, len(parts) + 1):
                    ancestors.add(CATEGORY_SEP.join(parts[:i]))
            for anc in ancestors:
                categories[anc] = categories.get(anc, 0) + 1
            for t in b.tag_list():
                tags[t] = tags.get(t, 0) + 1

        return {
            "total": len(books),
            "favorites": favorites,
            "formats": formats,
            "statuses": statuses,
            "categories": sorted(categories.items(), key=lambda x: normalize_tr(x[0])),
            "authors": sorted(authors.items(), key=lambda x: (-x[1], normalize_tr(x[0]))),
            "tags": sorted(tags.items(), key=lambda x: (-x[1], normalize_tr(x[0]))),
        }

    def remove_missing_files(self) -> int:
        """Diskte artık bulunmayan kayıtları ve sahipsiz kapak görsellerini temizler."""
        books = self.list_books()
        removed = 0
        with self._connect() as conn:
            for b in books:
                if not resolve_portable_path(b.file_path, self.db_path).exists():
                    conn.execute("DELETE FROM books WHERE id = ?", (b.id,))
                    if b.cover_path:
                        self._delete_unused_cover(conn, b.cover_path)
                    removed += 1
        self.cleanup_orphan_covers()
        return removed

    def export_csv(self, out_path: Path) -> int:
        books = self.list_books()
        fields = [
            "id", "pub_type", "title", "author", "translator", "fmt", "publisher", "year", "language",
            "isbn", "series", "category", "pages", "file_size", "status", "rating",
            "favorite", "tags", "notes", "file_path", "added_at",
        ]
        with out_path.open("w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=fields)
            writer.writeheader()
            for b in books:
                row = asdict(b)
                writer.writerow({k: row[k] for k in fields})
        return len(books)

    def export_json(self, out_path: Path) -> int:
        books = self.list_books()
        data = [asdict(b) for b in books]
        out_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        return len(books)

    def _import_records(self, records: List[Dict[str, Any]]) -> Dict[str, int]:
        """CSV veya JSON kayıtlarını kütüphaneye aktarır (mevcutsa günceller, yoksa ekler)."""
        added = 0
        updated = 0
        skipped = 0

        def _to_int(val: Any, default: int = 0) -> int:
            try:
                return int(str(val).strip())
            except Exception:
                return default

        for rec in records:
            if not isinstance(rec, dict):
                skipped += 1
                continue
            fp = str(rec.get("file_path") or "").strip()
            title = str(rec.get("title") or "").strip()
            if not fp and not title:
                skipped += 1
                continue
            if not fp:
                skipped += 1
                continue

            fmt = str(rec.get("fmt") or Path(fp).suffix.lstrip(".") or "PDF").strip().upper()
            pub_type = str(rec.get("pub_type") or "Kitap").strip()
            if pub_type not in PUB_TYPES:
                pub_type = "Kitap"
            status = str(rec.get("status") or "Okunacak").strip()
            if status not in READING_STATUSES:
                status = "Okunacak"
            cats_fmt = format_categories(parse_categories(str(rec.get("category") or "")))
            for cname in parse_categories(cats_fmt):
                self.add_category(cname)

            with self._connect() as conn:
                existing = conn.execute(
                    "SELECT id FROM books WHERE file_path = ?", (fp,)
                ).fetchone()
                if existing:
                    conn.execute(
                        """
                        UPDATE books SET
                            pub_type=?, title=?, author=?, translator=?, publisher=?, year=?,
                            language=?, isbn=?, series=?, category=?, status=?, rating=?,
                            favorite=?, tags=?, notes=?
                        WHERE id=?
                        """,
                        (
                            pub_type,
                            title or Path(fp).stem,
                            str(rec.get("author") or "Bilinmeyen Yazar").strip(),
                            str(rec.get("translator") or "").strip(),
                            str(rec.get("publisher") or "").strip(),
                            str(rec.get("year") or "").strip(),
                            str(rec.get("language") or "").strip(),
                            str(rec.get("isbn") or "").strip(),
                            str(rec.get("series") or "").strip(),
                            cats_fmt,
                            status,
                            max(0, min(5, _to_int(rec.get("rating"), 0))),
                            1 if _to_int(rec.get("favorite"), 0) else 0,
                            str(rec.get("tags") or "").strip(),
                            str(rec.get("notes") or "").strip(),
                            existing["id"],
                        ),
                    )
                    updated += 1
                else:
                    book = Book(
                        file_path=fp,
                        file_hash=str(rec.get("file_hash") or ""),
                        fmt=fmt,
                        pub_type=pub_type,
                        title=title or Path(fp).stem,
                        author=str(rec.get("author") or "Bilinmeyen Yazar").strip(),
                        translator=str(rec.get("translator") or "").strip(),
                        publisher=str(rec.get("publisher") or "").strip(),
                        year=str(rec.get("year") or "").strip(),
                        language=str(rec.get("language") or "").strip(),
                        isbn=str(rec.get("isbn") or "").strip(),
                        series=str(rec.get("series") or "").strip(),
                        category=cats_fmt,
                        pages=_to_int(rec.get("pages"), 0),
                        file_size=_to_int(rec.get("file_size"), 0),
                        description=str(rec.get("description") or "").strip(),
                        tags=str(rec.get("tags") or "").strip(),
                        rating=max(0, min(5, _to_int(rec.get("rating"), 0))),
                        status=status,
                        favorite=1 if _to_int(rec.get("favorite"), 0) else 0,
                        notes=str(rec.get("notes") or "").strip(),
                        cover_path=str(rec.get("cover_path") or "").strip(),
                        added_at=str(rec.get("added_at") or datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
                    )
                    _, is_new = self.upsert_book(book)
                    if is_new:
                        added += 1
                    else:
                        skipped += 1
        return {"added": added, "updated": updated, "skipped": skipped}

    def import_csv(self, in_path: Path) -> Dict[str, int]:
        raw = Path(in_path).read_text(encoding="utf-8-sig")
        first_line = raw.splitlines()[0] if raw.splitlines() else ""
        # Türkçe Excel genelde ';' ayırıcı kullanır; otomatik algıla
        delim = ";" if first_line.count(";") > first_line.count(",") else ","
        reader = csv.DictReader(raw.splitlines(), delimiter=delim)
        return self._import_records(list(reader))

    def import_json(self, in_path: Path) -> Dict[str, int]:
        data = json.loads(Path(in_path).read_text(encoding="utf-8"))
        if isinstance(data, list):
            return self._import_records(data)
        return {"added": 0, "updated": 0, "skipped": 0}

    # --- Kategoriler (Ana & Alt Kategori Destekli) ---
    def list_categories(self) -> List[str]:
        with self._connect() as conn:
            rows = conn.execute("SELECT name FROM categories ORDER BY name ASC").fetchall()
            raw_cats = {normalize_category_path(r["name"]) for r in rows if r["name"]}
            book_cats = conn.execute(
                "SELECT DISTINCT category FROM books WHERE category IS NOT NULL AND category != ''"
            ).fetchall()
            for r in book_cats:
                for bc in parse_categories(r["category"]):
                    raw_cats.add(bc)
        # Tüm üst kategorilerin de listede yer almasını sağla
        all_cats = set()
        for c in raw_cats:
            if not c:
                continue
            parts = c.split(CATEGORY_SEP)
            for i in range(1, len(parts) + 1):
                all_cats.add(CATEGORY_SEP.join(parts[:i]))
        return sorted(all_cats, key=lambda s: [normalize_tr(p) for p in s.split(CATEGORY_SEP)])

    def add_category(self, name: str, parent: str = "") -> bool:
        clean_name = normalize_category_path(name)
        clean_parent = normalize_category_path(parent)
        full_path = f"{clean_parent}{CATEGORY_SEP}{clean_name}" if clean_parent and clean_name else clean_name
        if not full_path:
            return False
        parts = full_path.split(CATEGORY_SEP)
        inserted = False
        with self._connect() as conn:
            for i in range(1, len(parts) + 1):
                anc = CATEGORY_SEP.join(parts[:i])
                cur = conn.execute("INSERT OR IGNORE INTO categories (name) VALUES (?)", (anc,))
                if cur.rowcount > 0:
                    inserted = True
        return inserted

    def rename_category(self, old_name: str, new_leaf_or_path: str) -> None:
        old_full = normalize_category_path(old_name)
        new_clean = normalize_category_path(new_leaf_or_path)
        if not old_full or not new_clean:
            return
        # Kullanıcı sadece alt kategori adını yazdıysa üst yolu koru
        if CATEGORY_SEP not in new_clean and CATEGORY_SEP in old_full:
            parent = old_full.rsplit(CATEGORY_SEP, 1)[0]
            new_full = f"{parent}{CATEGORY_SEP}{new_clean}"
        else:
            new_full = new_clean
        if new_full == old_full:
            return
        prefix = old_full + CATEGORY_SEP
        with self._connect() as conn:
            cats = [r["name"] for r in conn.execute("SELECT name FROM categories").fetchall()]
            for c in cats:
                cn = normalize_category_path(c)
                if cn == old_full:
                    conn.execute("INSERT OR IGNORE INTO categories (name) VALUES (?)", (new_full,))
                    conn.execute("DELETE FROM categories WHERE name = ?", (c,))
                elif cn.startswith(prefix):
                    target = new_full + CATEGORY_SEP + cn[len(prefix):]
                    conn.execute("INSERT OR IGNORE INTO categories (name) VALUES (?)", (target,))
                    conn.execute("DELETE FROM categories WHERE name = ?", (c,))
            books = conn.execute("SELECT id, category FROM books WHERE category != ''").fetchall()
            for b in books:
                updated_list = []
                changed = False
                for bn in parse_categories(b["category"]):
                    if bn == old_full:
                        updated_list.append(new_full)
                        changed = True
                    elif bn.startswith(prefix):
                        updated_list.append(new_full + CATEGORY_SEP + bn[len(prefix):])
                        changed = True
                    else:
                        updated_list.append(bn)
                if changed:
                    conn.execute(
                        "UPDATE books SET category = ? WHERE id = ?",
                        (format_categories(updated_list), b["id"]),
                    )

    def delete_category(self, name: str) -> None:
        target = normalize_category_path(name)
        if not target:
            return
        prefix = target + CATEGORY_SEP
        with self._connect() as conn:
            cats = [r["name"] for r in conn.execute("SELECT name FROM categories").fetchall()]
            for c in cats:
                cn = normalize_category_path(c)
                if cn == target or cn.startswith(prefix):
                    conn.execute("DELETE FROM categories WHERE name = ?", (c,))
            books = conn.execute("SELECT id, category FROM books WHERE category != ''").fetchall()
            for b in books:
                orig = parse_categories(b["category"])
                kept = [bn for bn in orig if not (bn == target or bn.startswith(prefix))]
                if len(kept) != len(orig):
                    conn.execute(
                        "UPDATE books SET category = ? WHERE id = ?",
                        (format_categories(kept), b["id"]),
                    )

    def add_category_to_books(self, book_ids: List[int], category: str) -> int:
        """Seçili kitaplara (mevcut kategorilerini koruyarak) yeni bir kategori ekler."""
        clean_cat = normalize_category_path(category)
        unique_ids = list(dict.fromkeys(int(i) for i in book_ids if i is not None))
        if not clean_cat or not unique_ids:
            return 0
        self.add_category(clean_cat)
        updated = 0
        with self._connect() as conn:
            for bid in unique_ids:
                row = conn.execute("SELECT category FROM books WHERE id = ?", (bid,)).fetchone()
                if not row:
                    continue
                cats = parse_categories(row["category"] or "")
                if clean_cat not in cats:
                    cats.append(clean_cat)
                    conn.execute(
                        "UPDATE books SET category = ? WHERE id = ?",
                        (format_categories(cats), bid),
                    )
                updated += 1
        return updated

    def remove_category_from_books(self, book_ids: List[int], category: str) -> int:
        """Seçili kitaplardan yalnızca belirtilen kategoriyi çıkarır (diğer kategorileri korur)."""
        target = normalize_category_path(category)
        unique_ids = list(dict.fromkeys(int(i) for i in book_ids if i is not None))
        if not target or not unique_ids:
            return 0
        updated = 0
        with self._connect() as conn:
            for bid in unique_ids:
                row = conn.execute("SELECT category FROM books WHERE id = ?", (bid,)).fetchone()
                if not row:
                    continue
                orig = parse_categories(row["category"] or "")
                kept = [c for c in orig if c != target]
                if len(kept) != len(orig):
                    conn.execute(
                        "UPDATE books SET category = ? WHERE id = ?",
                        (format_categories(kept), bid),
                    )
                    updated += 1
        return updated

    def clear_categories_from_books(self, book_ids: List[int]) -> int:
        """Seçili kitapların tüm kategori atamalarını temizler."""
        unique_ids = list(dict.fromkeys(int(i) for i in book_ids if i is not None))
        if not unique_ids:
            return 0
        with self._connect() as conn:
            for bid in unique_ids:
                conn.execute("UPDATE books SET category = '' WHERE id = ?", (bid,))
        return len(unique_ids)

    def set_pub_type_for_books(self, book_ids: List[int], pub_type: str) -> int:
        """Seçili tek veya birden fazla eserin yayın türünü toplu olarak günceller."""
        ptype = pub_type if pub_type in PUB_TYPES else "Kitap"
        unique_ids = list(dict.fromkeys(int(i) for i in book_ids if i is not None))
        if not unique_ids:
            return 0
        with self._connect() as conn:
            for bid in unique_ids:
                conn.execute("UPDATE books SET pub_type = ? WHERE id = ?", (ptype, bid))
        return len(unique_ids)

    def set_book_cover(self, book_id: int, image_path: Path) -> Optional[str]:
        """Kitap için özel bir kapak görselini covers klasörüne kaydedip veritabanında günceller."""
        book = self.get_book(book_id)
        if not book or not Path(image_path).exists():
            return None
        covers_root = covers_dir_for_db(self.db_path)
        covers_root.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d%H%M%S%f")
        stem = book.file_hash or f"book_{book_id}"
        dest = covers_root / f"{stem}_c{stamp}.jpg"
        raw = Path(image_path).read_bytes()
        if not MetadataExtractor._save_cover_bytes(raw, dest):
            return None
        old_cover = book.cover_path
        with self._connect() as conn:
            conn.execute("UPDATE books SET cover_path = ? WHERE id = ?", (str(dest), book_id))
            if old_cover and old_cover != str(dest):
                self._delete_unused_cover(conn, old_cover)
        return str(dest)

    # --- İzlenen Klasörler ---
    def list_watched_folders(self) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, folder_path, added_at, last_scanned FROM watched_folders ORDER BY id ASC"
            ).fetchall()
        return [dict(r) for r in rows]

    def add_watched_folder(self, folder_path: Path) -> Tuple[int, bool]:
        resolved = str(Path(folder_path).resolve())
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT id FROM watched_folders WHERE folder_path = ?", (resolved,)
            ).fetchone()
            if existing:
                return int(existing["id"]), False
            cur = conn.execute(
                "INSERT INTO watched_folders (folder_path, added_at, last_scanned) VALUES (?, ?, ?)",
                (resolved, now, ""),
            )
            return int(cur.lastrowid), True

    def mark_folder_scanned(self, folder_path: Path) -> None:
        resolved = str(Path(folder_path).resolve())
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT id FROM watched_folders WHERE folder_path = ?", (resolved,)
            ).fetchone()
            if existing:
                conn.execute(
                    "UPDATE watched_folders SET last_scanned = ? WHERE id = ?",
                    (now, existing["id"]),
                )
            else:
                conn.execute(
                    "INSERT INTO watched_folders (folder_path, added_at, last_scanned) VALUES (?, ?, ?)",
                    (resolved, now, now),
                )

    def remove_watched_folder(self, folder_id: int) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM watched_folders WHERE id = ?", (folder_id,))

    def remove_books_in_folder(self, folder_path: Path) -> int:
        """Belirtilen klasör altındaki kitap kayıtlarını veritabanından kaldırır (diskteki dosyaları silmez)."""
        prefix = str(Path(folder_path).resolve()).rstrip("/\\")
        prefix_norm = prefix.lower() if platform.system() == "Windows" else prefix
        removed = 0
        with self._connect() as conn:
            rows = conn.execute("SELECT id, file_path, cover_path FROM books").fetchall()
            deleted_covers: List[str] = []
            for r in rows:
                fp = str(r["file_path"])
                fp_norm = fp.lower() if platform.system() == "Windows" else fp
                if (
                    fp_norm == prefix_norm
                    or fp_norm.startswith(prefix_norm + os.sep)
                    or fp_norm.startswith(prefix_norm + "/")
                    or fp_norm.startswith(prefix_norm + "\\")
                ):
                    conn.execute("DELETE FROM books WHERE id = ?", (r["id"],))
                    if r["cover_path"]:
                        deleted_covers.append(str(r["cover_path"]))
                    removed += 1
            for cp in deleted_covers:
                self._delete_unused_cover(conn, cp)
        return removed

    def update_watched_folder_path(self, folder_id: int, new_path: Path) -> int:
        """İzlenen klasörün yolunu günceller ve içindeki kitapların dosya yollarını otomatik düzeltir."""
        new_resolved = str(Path(new_path).resolve())
        updated_books = 0
        with self._connect() as conn:
            row = conn.execute(
                "SELECT folder_path FROM watched_folders WHERE id = ?", (folder_id,)
            ).fetchone()
            if not row:
                return 0
            old_path = str(row["folder_path"])
            if old_path == new_resolved:
                return 0

            # Hedef klasör zaten listede varsa eski kaydı kaldır, yoksa güncelle
            dup = conn.execute(
                "SELECT id FROM watched_folders WHERE folder_path = ? AND id != ?",
                (new_resolved, folder_id),
            ).fetchone()
            if dup:
                conn.execute("DELETE FROM watched_folders WHERE id = ?", (folder_id,))
            else:
                conn.execute(
                    "UPDATE watched_folders SET folder_path = ? WHERE id = ?",
                    (new_resolved, folder_id),
                )

            # Eski klasör altındaki kitapların yollarını yeni klasöre yönlendir
            old_prefix = old_path.rstrip("/\\")
            old_prefix_norm = old_prefix.lower() if platform.system() == "Windows" else old_prefix
            books = conn.execute("SELECT id, file_path FROM books").fetchall()
            for b in books:
                fp = str(b["file_path"])
                fp_norm = fp.lower() if platform.system() == "Windows" else fp
                if fp_norm == old_prefix_norm or fp_norm.startswith(old_prefix_norm + os.sep) or fp_norm.startswith(old_prefix_norm + "/") or fp_norm.startswith(old_prefix_norm + "\\"):
                    rel = fp[len(old_prefix):].lstrip("/\\")
                    new_fp = str(Path(new_resolved) / rel) if rel else new_resolved
                    try:
                        conn.execute("UPDATE books SET file_path = ? WHERE id = ?", (new_fp, b["id"]))
                        updated_books += 1
                    except sqlite3.IntegrityError:
                        pass
        return updated_books


# =============================================================================
# Klasör Tarayıcı
# =============================================================================

class LibraryScanner:
    """Belirtilen klasörü özyinelemeli tarar ve PDF/EPUB kitapları veritabanına ekler."""

    def __init__(self, db: LibraryDB, extractor: Optional[MetadataExtractor] = None):
        self.db = db
        self.extractor = extractor or MetadataExtractor()

    def scan_directory(
        self,
        folder: Path,
        progress_cb: Optional[Callable[[int, int, str], None]] = None,
        cancel_event: Optional[threading.Event] = None,
    ) -> Dict[str, int]:
        files: List[Path] = []
        for root, _, filenames in os.walk(folder):
            for name in filenames:
                p = Path(root) / name
                if p.suffix.lower() in SUPPORTED_EXTS:
                    files.append(p)

        added = 0
        skipped = 0
        errors = 0
        total = len(files)

        for idx, fpath in enumerate(files, start=1):
            if cancel_event is not None and cancel_event.is_set():
                break
            if progress_cb:
                progress_cb(idx, total, fpath.name)
            try:
                book = self.extractor.extract(fpath)
                _, is_new = self.db.upsert_book(book)
                if is_new:
                    added += 1
                else:
                    skipped += 1
            except Exception:
                errors += 1

        self.db.mark_folder_scanned(folder)
        return {"total": total, "added": added, "skipped": skipped, "errors": errors}


# =============================================================================
# Dahili Okuyucu Yardımcıları (EPUB Bölüm & PDF Sayfa Okuma)
# =============================================================================

def read_epub_chapters(file_path: Path) -> List[Tuple[str, str]]:
    """EPUB içindeki bölümleri (başlık, düz metin) listesi olarak çıkarır."""
    chapters: List[Tuple[str, str]] = []
    try:
        with zipfile.ZipFile(file_path, "r") as zf:
            opf_path = MetadataExtractor._find_opf_path(zf)
            if not opf_path:
                return chapters
            opf_dir = posixpath.dirname(opf_path)
            root = ET.fromstring(zf.read(opf_path))

            manifest: Dict[str, str] = {}
            for el in root.iter():
                if el.tag.lower().endswith("}item") or el.tag.lower() == "item":
                    manifest[el.attrib.get("id", "")] = el.attrib.get("href", "")

            spine_ids: List[str] = []
            for el in root.iter():
                if el.tag.lower().endswith("}itemref") or el.tag.lower() == "itemref":
                    idref = el.attrib.get("idref")
                    if idref:
                        spine_ids.append(idref)

            for idx, idref in enumerate(spine_ids, start=1):
                href = manifest.get(idref)
                if not href:
                    continue
                full_path = posixpath.normpath(posixpath.join(opf_dir, href)) if opf_dir else href
                full_path = full_path.lstrip("/")
                if full_path not in zf.namelist():
                    continue
                raw = zf.read(full_path).decode("utf-8", errors="ignore")
                title_match = re.search(r"(?is)<(title|h1|h2)[^>]*>(.*?)</\1>", raw)
                title = strip_html(title_match.group(2)) if title_match else f"Bölüm {idx}"
                title = title[:60] or f"Bölüm {idx}"
                text = strip_html(raw)
                if text:
                    chapters.append((title, text))
    except Exception:
        pass
    return chapters


def _apply_yellow_highlights(pil_img: Any, boxes: List[Tuple[float, float, float, float]]) -> Any:
    """PIL Image üzerine yarı saydam fosforlu sarı vurgulama katmanı çizer."""
    if not boxes or not HAS_PIL:
        return pil_img
    base = pil_img.convert("RGBA")
    overlay = Image.new("RGBA", base.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    for x0, y0, x1, y1 in boxes:
        draw.rectangle(
            [max(0, x0 - 2), max(0, y0 - 2), x1 + 2, y1 + 2],
            fill=(255, 240, 0, 115),
            outline=(234, 179, 8, 210),
            width=1,
        )
    return Image.alpha_composite(base, overlay).convert("RGB")


def _find_highlight_spans(text: str, query: str) -> List[Tuple[int, int]]:
    """Düz metinde (EPUB veya PDF metin modu) aranan ifadenin (başlangıç, bitiş) indekslerini bulur."""
    q_raw = (query or "").strip()
    if not text or not q_raw:
        return []
    spans: List[Tuple[int, int]] = []
    # 1. Doğrudan büyük/küçük harf duyarsız arama
    for m in re.finditer(re.escape(q_raw), text, flags=re.IGNORECASE):
        spans.append((m.start(), m.end()))
    if spans:
        return spans
    # 2. Türkçe/Farsça/Arapça normalize eşleştirme (karakter bazlı indeks eşleme)
    q_norm = normalize_tr(q_raw)
    if not q_norm:
        return []
    norm_chars: List[str] = []
    orig_idx: List[int] = []
    for i, ch in enumerate(text):
        nc = normalize_tr(ch)
        for c in nc:
            norm_chars.append(c)
            orig_idx.append(i)
    norm_str = "".join(norm_chars)
    start = 0
    while True:
        pos = norm_str.find(q_norm, start)
        if pos == -1:
            break
        end_pos = min(pos + len(q_norm) - 1, len(orig_idx) - 1)
        spans.append((orig_idx[pos], orig_idx[end_pos] + 1))
        start = pos + len(q_norm)
    return spans


def render_pdf_page_image(
    file_path: Path,
    page_index: int,
    scale: float = 1.2,
    highlight_query: str = "",
) -> Any:
    """PDF'in belirtilen sayfasını PIL Image olarak döndürür; highlight_query varsa fosforlu sarı işaretler."""
    _ensure_pdf_backends()
    if not HAS_PIL:
        return None
    if HAS_FITZ:
        doc = fitz.open(str(file_path))
        try:
            page = doc[page_index]
            pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale))
            img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
            q = (highlight_query or "").strip()
            if q:
                rects = list(page.search_for(q))
                if not rects and _AR_SCRIPT_RE.search(q):
                    rects = list(page.search_for(q[::-1]))
                if not rects:
                    # Kelime bazlı normalize eşleştirme (Türkçe/Farsça/Arapça farkları için)
                    q_words = [w for w in normalize_tr(q).split() if len(w) >= 2]
                    if q_words:
                        for winfo in page.get_text("words"):
                            wx0, wy0, wx1, wy1, wtxt = winfo[:5]
                            wn = normalize_tr(wtxt)
                            if any(qw in wn or (_AR_SCRIPT_RE.search(qw) and qw[::-1] in wn) for qw in q_words):
                                rects.append(fitz.Rect(wx0, wy0, wx1, wy1))
                boxes = [(r.x0 * scale, r.y0 * scale, r.x1 * scale, r.y1 * scale) for r in rects]
                img = _apply_yellow_highlights(img, boxes)
            return img
        finally:
            doc.close()
    if HAS_PDFIUM:
        pdf = pdfium.PdfDocument(str(file_path))
        try:
            page = pdf[page_index]
            bitmap = page.render(scale=scale)
            img = bitmap.to_pil().convert("RGB")
            page.close()
            return img
        finally:
            pdf.close()
    return None


def extract_pdf_page_text(file_path: Path, page_index: int) -> Tuple[str, int]:
    """PDF'in belirtilen sayfasının metnini ve toplam sayfa sayısını döndürür."""
    _ensure_pdf_backends()
    if HAS_PYPDF:
        reader = PdfReader(str(file_path))
        total = len(reader.pages)
        if 0 <= page_index < total:
            return reader.pages[page_index].extract_text() or "", total
        return "", total
    if HAS_FITZ:
        doc = fitz.open(str(file_path))
        try:
            total = len(doc)
            if 0 <= page_index < total:
                return doc[page_index].get_text() or "", total
            return "", total
        finally:
            doc.close()
    return "", 0


def _find_query_in_text(flat_text: str, norm_query: str) -> int:
    """Türkçe, Farsça ve Arapça metinlerde (ters sırayla çıkarılmış eski PDF'ler dahil) eşleşme konumu bulur."""
    norm_flat = normalize_tr(flat_text)
    pos = norm_flat.find(norm_query)
    if pos != -1:
        return pos
    if _AR_SCRIPT_RE.search(norm_query):
        # Bazı eski Farsça/Arapça PDF'lerde metin görsel (ters) sırada çıkarılır
        rev_q = norm_query[::-1]
        pos_rev = norm_flat.find(rev_q)
        if pos_rev != -1:
            return pos_rev
        # Yarım boşluk (ZWNJ) farkı için boşluksuz kontrol
        q_comp = norm_query.replace(" ", "")
        if q_comp and q_comp in norm_flat.replace(" ", ""):
            return 0
    return -1


def _make_snippet(text: str, pos: int, qlen: int, radius: int = 65) -> str:
    clean = re.sub(r"\s+", " ", text)
    # pos yaklaşık konumu korur; gerekirse normalize edilmiş metinde yeniden bul
    start = max(0, pos - radius)
    end = min(len(clean), pos + qlen + radius)
    prefix = "…" if start > 0 else ""
    suffix = "…" if end < len(clean) else ""
    return f"{prefix}{clean[start:end].strip()}{suffix}"


def search_book_fulltext(
    book: Book,
    query: str,
    max_hits: int = 5,
    cancel_event: Optional[threading.Event] = None,
    db_path: Path = DEFAULT_DB_PATH,
) -> List[Tuple[int, str, str]]:
    """Kitabın (PDF veya EPUB) iç metninde arama yapar. (sayfa/bölüm_indeksi, konum_etiketi, özet_metin) listesi döndürür."""
    q = normalize_tr(query.strip())
    if not q:
        return []
    fpath = resolve_portable_path(book.file_path, db_path)
    if not fpath.exists():
        return []

    hits: List[Tuple[int, str, str]] = []
    if book.fmt == "EPUB":
        chapters = read_epub_chapters(fpath)
        for idx, (ctitle, ctext) in enumerate(chapters):
            if cancel_event is not None and cancel_event.is_set():
                break
            flat = re.sub(r"\s+", " ", ctext)
            pos = _find_query_in_text(flat, q)
            if pos != -1:
                label = f"Bölüm {idx + 1}: {ctitle[:22]}"
                hits.append((idx, label, _make_snippet(flat, pos, len(q))))
                if len(hits) >= max_hits:
                    break
        return hits

    # PDF tam metin arama (PyMuPDF çok hızlıdır; yoksa pypdf kullanılır)
    _ensure_pdf_backends()
    if HAS_FITZ:
        try:
            doc = fitz.open(str(fpath))
            try:
                for pno in range(len(doc)):
                    if cancel_event is not None and cancel_event.is_set():
                        break
                    txt = doc[pno].get_text() or ""
                    flat = re.sub(r"\s+", " ", txt)
                    pos = _find_query_in_text(flat, q)
                    if pos != -1:
                        hits.append((pno, f"Sayfa {pno + 1}", _make_snippet(flat, pos, len(q))))
                        if len(hits) >= max_hits:
                            break
            finally:
                doc.close()
        except Exception:
            pass
    elif HAS_PYPDF:
        try:
            reader = PdfReader(str(fpath))
            for pno, page in enumerate(reader.pages):
                if cancel_event is not None and cancel_event.is_set():
                    break
                txt = page.extract_text() or ""
                flat = re.sub(r"\s+", " ", txt)
                pos = _find_query_in_text(flat, q)
                if pos != -1:
                    hits.append((pno, f"Sayfa {pno + 1}", _make_snippet(flat, pos, len(q))))
                    if len(hits) >= max_hits:
                        break
        except Exception:
            pass
    return hits


def _format_single_apa_author(raw_name: str) -> str:
    """'Ahmet Can Yılmaz' -> 'Yılmaz, A. C.' biçimine çevirir."""
    name = raw_name.strip()
    if not name or normalize_tr(name) in ("bilinmeyen yazar", "unknown", "yazar yok"):
        return ""
    # Zaten "Soyad, A." biçimindeyse koru
    if "," in name:
        parts = [p.strip() for p in name.split(",", 1)]
        surname = parts[0]
        given = parts[1] if len(parts) > 1 else ""
        initials = " ".join(f"{tok[0].upper()}." for tok in given.split() if tok)
        return f"{surname}, {initials}".strip(", ")
    tokens = [t for t in name.split() if t]
    if len(tokens) == 1:
        return tokens[0]
    surname = tokens[-1]
    initials = " ".join(f"{tok[0].upper()}." for tok in tokens[:-1] if tok)
    return f"{surname}, {initials}"


def _split_authors(raw_authors: str) -> List[str]:
    if not raw_authors:
        return []
    # ';' veya '&' veya ' ve ' veya ',' (ama 'Soyad, Ad' değilse) ile ayır
    if ";" in raw_authors:
        parts = [p.strip() for p in raw_authors.split(";") if p.strip()]
    elif " & " in raw_authors:
        parts = [p.strip() for p in raw_authors.split(" & ") if p.strip()]
    elif " ve " in raw_authors:
        parts = [p.strip() for p in raw_authors.split(" ve ") if p.strip()]
    else:
        parts = [p.strip() for p in raw_authors.split(",") if p.strip()]
    return [p for p in parts if normalize_tr(p) not in ("bilinmeyen yazar", "unknown", "yazar yok")]


def _format_apa_translator_name(raw_name: str) -> str:
    """'Ayşe Demir' -> 'A. Demir' (APA 7 çevirmen biçimi)."""
    name = raw_name.strip()
    if not name:
        return ""
    if "," in name:
        parts = [p.strip() for p in name.split(",", 1)]
        surname = parts[0]
        given = parts[1] if len(parts) > 1 else ""
        initials = " ".join(f"{tok[0].upper()}." for tok in given.split() if tok)
        return f"{initials} {surname}".strip()
    tokens = [t for t in name.split() if t]
    if len(tokens) == 1:
        return tokens[0]
    surname = tokens[-1]
    initials = " ".join(f"{tok[0].upper()}." for tok in tokens[:-1] if tok)
    return f"{initials} {surname}".strip()


def format_apa7_citation(
    author: str,
    year: str,
    title: str,
    publisher: str = "",
    edition: str = "",
    translator: str = "",
    lang: str = "tr",
    pub_type: str = "Kitap",
    container: str = "",
    editor: str = "",
    volume: str = "",
    issue: str = "",
    pages: str = "",
    doi_url: str = "",
) -> Tuple[str, str]:
    """Seçilen yayın türüne göre APA 7 formatında (kaynakça_metni, metin_içi_atıf) döndürür."""
    authors_raw = _split_authors(author)
    formatted_authors = [a for a in (_format_single_apa_author(x) for x in authors_raw) if a]
    no_date = "n.d." if lang == "en" else "t.y."
    et_al = "et al." if lang == "en" else "vd."
    trans_lbl = "Trans." if lang == "en" else "Çev."
    pp_lbl = "pp." if lang == "en" else "ss."
    yr = year.strip() if year and year.strip() else no_date
    clean_title = (title or ("Untitled" if lang == "en" else "Başlıksız Eser")).strip().rstrip(".")
    clean_pub = (publisher or "").strip().rstrip(".")
    clean_ed = (edition or "").strip()
    clean_cont = (container or "").strip().rstrip(".")
    clean_vol = (volume or "").strip()
    clean_iss = (issue or "").strip()
    clean_pages = (pages or "").strip()
    clean_doi = (doi_url or "").strip()

    # Yazar biçimlendirme
    if not formatted_authors:
        author_part = ""
        in_text_author = f'"{clean_title[:40]}"'
    elif len(formatted_authors) == 1:
        author_part = formatted_authors[0]
        in_text_author = formatted_authors[0].split(",")[0]
    elif len(formatted_authors) == 2:
        author_part = f"{formatted_authors[0]}, & {formatted_authors[1]}"
        s1 = formatted_authors[0].split(",")[0]
        s2 = formatted_authors[1].split(",")[0]
        in_text_author = f"{s1} & {s2}"
    elif len(formatted_authors) <= 20:
        author_part = ", ".join(formatted_authors[:-1]) + f", & {formatted_authors[-1]}"
        in_text_author = f"{formatted_authors[0].split(',')[0]} {et_al}"
    else:
        author_part = ", ".join(formatted_authors[:19]) + f", ... {formatted_authors[-1]}"
        in_text_author = f"{formatted_authors[0].split(',')[0]} {et_al}"

    if author_part and not author_part.endswith("."):
        author_part += "."

    # Çevirmen biçimlendirme
    translators_raw = _split_authors(translator)
    tr_formatted = [t for t in (_format_apa_translator_name(x) for x in translators_raw) if t]
    tr_str = ""
    if len(tr_formatted) == 1:
        tr_str = f"{tr_formatted[0]}, {trans_lbl}"
    elif len(tr_formatted) == 2:
        tr_str = f"{tr_formatted[0]} & {tr_formatted[1]}, {trans_lbl}"
    elif len(tr_formatted) > 2:
        tr_str = ", ".join(tr_formatted[:-1]) + f", & {tr_formatted[-1]}, {trans_lbl}"

    # Editör biçimlendirme (APA 7: A. Soyad, Ed. veya A. Soyad & B. Soyad, Eds.)
    editors_raw = _split_authors(editor)
    ed_formatted = [e for e in (_format_apa_translator_name(x) for x in editors_raw) if e]
    ed_lbl = "Eds." if (lang == "en" and len(ed_formatted) > 1) else "Ed."
    ed_str = ""
    if len(ed_formatted) == 1:
        ed_str = f"{ed_formatted[0]} ({ed_lbl})"
    elif len(ed_formatted) == 2:
        ed_str = f"{ed_formatted[0]} & {ed_formatted[1]} ({ed_lbl})"
    elif len(ed_formatted) > 2:
        ed_str = ", ".join(ed_formatted[:-1]) + f", & {ed_formatted[-1]} ({ed_lbl})"

    doi_part = f" {clean_doi}" if clean_doi else ""
    pub_part = f" {clean_pub}." if clean_pub else ""
    in_text = f"({in_text_author}, {yr})"

    ptype = pub_type if pub_type in PUB_TYPES else "Kitap"

    if ptype == "Makale":
        # Yazar, A. (Yıl). Makale başlığı. Dergi Adı, Cilt(Sayı), ss-ss. DOI
        journal_sec = ""
        if clean_cont:
            journal_sec = f" {clean_cont}"
            if clean_vol:
                journal_sec += f", {clean_vol}"
                if clean_iss:
                    journal_sec += f"({clean_iss})"
            if clean_pages:
                journal_sec += f", {clean_pages}"
            journal_sec += "."
        elif clean_pages:
            journal_sec = f" ({pp_lbl} {clean_pages})."
        if author_part:
            ref = f"{author_part} ({yr}). {clean_title}.{journal_sec}{doi_part}"
        else:
            ref = f"{clean_title}. ({yr}).{journal_sec}{doi_part}"
        return ref.strip(), in_text

    if ptype in ("Kitap Bölümü", "Ansiklopedi / Sözlük Maddesi"):
        # TR: Yazar, A. (Yıl). Bölüm/Madde başlığı. E. Editör (Ed.), Kitap/Ansiklopedi Adı (ss. 15-40) içinde. Yayınevi.
        # EN: Author, A. (Year). Chapter/Entry title. In E. Editor (Ed.), Book/Encyclopedia Title (pp. 15-40). Publisher.
        paren_items = [x for x in (tr_str, clean_ed, f"{pp_lbl} {clean_pages}" if clean_pages else "") if x]
        paren_sec = f" ({'; '.join(paren_items)})" if paren_items else ""
        cont_name = clean_cont or ("Kitap / Ansiklopedi Adı" if lang == "tr" else "Book / Encyclopedia Title")
        if lang == "en":
            in_sec = f" In {ed_str}, {cont_name}{paren_sec}." if ed_str else f" In {cont_name}{paren_sec}."
        else:
            in_sec = f" {ed_str}, {cont_name}{paren_sec} içinde." if ed_str else f" {cont_name}{paren_sec} içinde."
        if author_part:
            ref = f"{author_part} ({yr}). {clean_title}.{in_sec}{pub_part}{doi_part}"
        else:
            ref = f"{clean_title}. ({yr}).{in_sec}{pub_part}{doi_part}"
        return ref.strip(), in_text

    if ptype == "Tez":
        # Yazar, A. (Yıl). Tez başlığı [Yüksek lisans / Doktora tezi, Üniversite]. Yayınevi/Arşiv.
        thesis_lbl = clean_ed or ("Master's / Doctoral thesis" if lang == "en" else "Yüksek lisans / Doktora tezi")
        inst = clean_cont or clean_pub
        bracket = f" [{thesis_lbl}, {inst}]" if inst else f" [{thesis_lbl}]"
        if author_part:
            ref = f"{author_part} ({yr}). {clean_title}{bracket}.{doi_part}"
        else:
            ref = f"{clean_title}{bracket}. ({yr}).{doi_part}"
        return ref.strip(), in_text

    if ptype == "Bildiri":
        # Yazar, A. (Yıl). Bildiri başlığı [Sözlü bildiri]. Konferans Adı. Yayınevi. DOI
        pres_lbl = clean_ed or ("Paper presentation" if lang == "en" else "Sözlü bildiri")
        conf_sec = f" {clean_cont}." if clean_cont else ""
        if author_part:
            ref = f"{author_part} ({yr}). {clean_title} [{pres_lbl}].{conf_sec}{pub_part}{doi_part}"
        else:
            ref = f"{clean_title} [{pres_lbl}]. ({yr}).{conf_sec}{pub_part}{doi_part}"
        return ref.strip(), in_text

    if ptype == "Rapor":
        # Yazar, A. (Yıl). Rapor başlığı (Rapor No. ...). Kurum. DOI/URL
        rep_no = f" ({clean_ed})" if clean_ed else ""
        org_part = f" {clean_cont or clean_pub}." if (clean_cont or clean_pub) else ""
        if author_part:
            ref = f"{author_part} ({yr}). {clean_title}{rep_no}.{org_part}{doi_part}"
        else:
            ref = f"{clean_title}{rep_no}. ({yr}).{org_part}{doi_part}"
        return ref.strip(), in_text

    if ptype == "Web Sayfası":
        # Yazar, A. (Yıl). Sayfa başlığı. Site Adı. URL
        site_part = f" {clean_cont or clean_pub}." if (clean_cont or clean_pub) else ""
        if author_part:
            ref = f"{author_part} ({yr}). {clean_title}.{site_part}{doi_part}"
        else:
            ref = f"{clean_title}. ({yr}).{site_part}{doi_part}"
        return ref.strip(), in_text

    # Varsayılan: Kitap (Book)
    paren_items = [x for x in (tr_str, clean_ed) if x]
    ed_part = f" ({'; '.join(paren_items)})" if paren_items else ""
    if author_part:
        ref = f"{author_part} ({yr}). {clean_title}{ed_part}.{pub_part}{doi_part}"
    else:
        ref = f"{clean_title}{ed_part}. ({yr}).{pub_part}{doi_part}"
    return ref.strip(), in_text


def extract_book_imprint(book: Book, db_path: Path = DEFAULT_DB_PATH) -> Dict[str, str]:
    """Kitabın ilk sayfalarından (künye) eksik yıl, ISBN, yayınevi ve baskı bilgilerini tarar."""
    found: Dict[str, str] = {
        "title": book.title or "",
        "author": "" if normalize_tr(book.author) == "bilinmeyen yazar" else (book.author or ""),
        "translator": book.translator or "",
        "year": book.year or "",
        "publisher": book.publisher or "",
        "isbn": book.isbn or "",
        "edition": "",
    }
    fpath = resolve_portable_path(book.file_path, db_path)
    if not fpath.exists():
        return found

    sample_chunks: List[str] = []
    if book.fmt == "EPUB":
        for _, txt in read_epub_chapters(fpath)[:4]:
            sample_chunks.append(txt[:3000])
    else:
        _ensure_pdf_backends()
        if HAS_FITZ:
            try:
                doc = fitz.open(str(fpath))
                try:
                    for i in range(min(6, len(doc))):
                        sample_chunks.append(doc[i].get_text() or "")
                finally:
                    doc.close()
            except Exception:
                pass
        elif HAS_PYPDF:
            try:
                reader = PdfReader(str(fpath))
                for i in range(min(6, len(reader.pages))):
                    sample_chunks.append(reader.pages[i].extract_text() or "")
            except Exception:
                pass

    full_text = "\n".join(sample_chunks)
    if not full_text.strip():
        return found

    # ISBN
    if not found["isbn"]:
        m_isbn = re.search(
            r"(?i)ISBN(?:-1[03])?\s*[:\-]?\s*((?:97[89][\-\s]?)?[0-9][0-9\-\s]{8,15}[0-9Xx])",
            full_text,
        )
        if m_isbn:
            found["isbn"] = re.sub(r"\s+", "-", m_isbn.group(1).strip())

    # Yıl (künye satırlarında 1900-2029 arası)
    if not found["year"]:
        m_yr = re.search(
            r"(?i)(?:bas[ıi]m|bask[ıi]|copyright|©|yay[ıi]n\s*y[ıi]l[ıi]|tarih|published)[^\n]{0,25}\b(19\d{2}|20[0-2]\d)\b",
            full_text,
        )
        if not m_yr:
            m_yr = re.search(r"\b(19[5-9]\d|20[0-2]\d)\b", full_text)
        if m_yr:
            found["year"] = m_yr.group(1)

    # Baskı
    m_ed = re.search(
        r"(?i)\b(\d+\.\s*(?:bas[ıi]m|bask[ıi]|bs\.)|\d+(?:st|nd|rd|th)\s+ed\.?)",
        full_text,
    )
    if m_ed:
        found["edition"] = m_ed.group(1).strip()

    # Yayınevi
    if not found["publisher"]:
        pub_pat = re.compile(
            r"(?i)^.{2,65}?(?:yay[ıi]nlar[ıi]|yay[ıi]nevi|yay[ıi]n\s+evi|kitabevi|bas[ıi]m|neşriyat|press|publishing|publications)\b.{0,20}$"
        )
        for line in full_text.splitlines():
            clean_line = re.sub(r"\s+", " ", line).strip(" :•|-")
            if 4 <= len(clean_line) <= 75 and pub_pat.match(clean_line):
                found["publisher"] = clean_line
                break

    # Çevirmen
    if not found["translator"]:
        m_tr = re.search(
            r"(?i)(?:çevirmen|çeviren|çev\.|translated\s+by)\s*[:\-]?\s*([^\n\r;|]{3,60})",
            full_text,
        )
        if m_tr:
            found["translator"] = re.sub(r"\s+", " ", m_tr.group(1)).strip(" .,:;-")

    return found


# =============================================================================
# Masaüstü Arayüzü
# =============================================================================

UI_TEXTS: Dict[str, Dict[str, str]] = {
    "tr": {
        "scan_folder": "📁 Klasör Tara",
        "watched_folders": "📂 İzlenen Klasörler",
        "add_books": "➕ Kitap Ekle",
        "search_placeholder": "Kitap, yazar, kategori ara...",
        "search_inside": "🔎 İçerikte Ara",
        "view_grid": "▦ Raf",
        "view_list": "☰ Liste",
        "theme_light": "☀",
        "theme_dark": "🌙",
        "tools_btn": "⚙ Araçlar ▾",
        "export": "⬇ Dışa Aktar",
        "clean_missing": "🧹 Eksikleri Temizle",
        "database": "🗄 Veritabanı",
        "lang_btn": "🌐 EN",
        "library": "KÜTÜPHANE",
        "add_category": "+ Kategori",
        "all_books": "📚 Tüm Kitaplar",
        "categories": "Kategoriler",
        "favorites": "★ Favoriler",
        "formats": "Formatlar",
        "reading_status": "Okuma Durumu",
        "authors": "Yazarlar",
        "tags": "Etiketler",
        "no_book": "Kitap Seçilmedi",
        "open": "📖 Aç",
        "read_inside": "👁 Dahili Oku",
        "save": "💾 Kaydet",
        "saved": "✔ Kaydedildi!",
        "remove": "🗑 Kaldır",
        "pick_cats": "☑ Seç",
        "fld_pub_type": "Yayın Türü",
        "fld_title": "Başlık",
        "fld_author": "Yazar",
        "fld_translator": "Çevirmen",
        "fld_categories": "Kategoriler (birden fazla seçilebilir)",
        "fld_publisher": "Yayınevi",
        "fld_year": "Yıl",
        "fld_series": "Seri",
        "fld_isbn": "ISBN",
        "fld_tags": "Etiketler (virgülle)",
        "fld_status_rating": "Okuma Durumu & Puan",
        "fld_favorite": "★ Favori",
        "fld_notes": "Notlar / Özet",
        "col_title": "Başlık",
        "col_author": "Yazar",
        "col_fmt": "Format",
        "col_pages": "Sayfa",
        "col_size": "Boyut",
        "col_rating": "Puan",
        "col_status": "Durum",
        "col_tags": "Etiketler",
        "first_page": "⏮ Başa",
        "prev_page": "◀ Önceki",
        "next_page": "Sonraki ▶",
        "last_page": "Sona ⏭",
        "showing": "Gösterilen",
        "books_word": "kitap",
        "db_word": "Veritabanı",
        "empty_shelf": "Kütüphanede gösterilecek kitap yok.\n'Klasör Tara' ile PDF veya EPUB ekleyin.",
        "ctx_open": "📖 Kitabı Aç",
        "ctx_reader": "👁 Dahili Okuyucu",
        "ctx_folder": "📂 Klasörü Göster",
        "ctx_cover": "🖼 Kapak Resmi Değiştir...",
        "ctx_add_cat_1": "📂 Kategoriye Ekle",
        "ctx_add_cat_n": "📂 Seçili {n} Kitabı Kategoriye Ekle",
        "ctx_rem_cat_1": "➖ Kategoriden Çıkar",
        "ctx_rem_cat_n": "➖ Seçili {n} Kitabı Kategoriden Çıkar",
        "ctx_ft_1": "🔎 Bu Eserde Metin Ara...",
        "ctx_ft_n": "🔎 Seçili {n} Eserde Metin Ara...",
        "ctx_sel_all": "☑ Sayfadaki Tümünü Seç (Ctrl+A)",
        "ctx_del_1": "🗑 Kitabı Kaldır",
        "ctx_del_n": "🗑 Seçili {n} Kitabı Kaldır",
        "ctx_manage_cats": "➕ Yeni Kategori Yönetimi...",
        "ctx_clear_cats": "🧹 Tüm Kategorilerini Temizle",
        "ctx_pub_type_1": "🏷 Yayın Türünü Değiştir",
        "ctx_pub_type_n": "🏷 Seçili {n} Eserin Türünü Değiştir",
    },
    "en": {
        "scan_folder": "📁 Scan Folder",
        "watched_folders": "📂 Watched Folders",
        "add_books": "➕ Add Books",
        "search_placeholder": "Search title, author, category...",
        "search_inside": "🔎 Search Inside",
        "view_grid": "▦ Shelf",
        "view_list": "☰ List",
        "theme_light": "☀",
        "theme_dark": "🌙",
        "tools_btn": "⚙ Tools ▾",
        "export": "⬇ Export",
        "clean_missing": "🧹 Clean Missing",
        "database": "🗄 Database",
        "lang_btn": "🌐 TR",
        "library": "LIBRARY",
        "add_category": "+ Category",
        "all_books": "📚 All Books",
        "categories": "Categories",
        "favorites": "★ Favorites",
        "formats": "Formats",
        "reading_status": "Reading Status",
        "authors": "Authors",
        "tags": "Tags",
        "no_book": "No Book Selected",
        "open": "📖 Open",
        "read_inside": "👁 Read Inside",
        "save": "💾 Save",
        "saved": "✔ Saved!",
        "remove": "🗑 Remove",
        "pick_cats": "☑ Pick",
        "fld_pub_type": "Publication Type",
        "fld_title": "Title",
        "fld_author": "Author",
        "fld_translator": "Translator",
        "fld_categories": "Categories (multi-select)",
        "fld_publisher": "Publisher",
        "fld_year": "Year",
        "fld_series": "Series",
        "fld_isbn": "ISBN",
        "fld_tags": "Tags (comma-separated)",
        "fld_status_rating": "Reading Status & Rating",
        "fld_favorite": "★ Favorite",
        "fld_notes": "Notes / Summary",
        "col_title": "Title",
        "col_author": "Author",
        "col_fmt": "Format",
        "col_pages": "Pages",
        "col_size": "Size",
        "col_rating": "Rating",
        "col_status": "Status",
        "col_tags": "Tags",
        "first_page": "⏮ First",
        "prev_page": "◀ Prev",
        "next_page": "Next ▶",
        "last_page": "Last ⏭",
        "showing": "Showing",
        "books_word": "books",
        "db_word": "Database",
        "empty_shelf": "No books to display.\nClick 'Scan Folder' to add PDF or EPUB files.",
        "ctx_open": "📖 Open Book",
        "ctx_reader": "👁 Built-in Reader",
        "ctx_folder": "📂 Show Folder",
        "ctx_cover": "🖼 Change Cover Image...",
        "ctx_add_cat_1": "📂 Add to Category",
        "ctx_add_cat_n": "📂 Add {n} Selected to Category",
        "ctx_rem_cat_1": "➖ Remove from Category",
        "ctx_rem_cat_n": "➖ Remove {n} Selected from Category",
        "ctx_ft_1": "🔎 Search Inside This Book...",
        "ctx_ft_n": "🔎 Search Inside {n} Selected Books...",
        "ctx_sel_all": "☑ Select All on Page (Ctrl+A)",
        "ctx_del_1": "🗑 Remove Book",
        "ctx_del_n": "🗑 Remove {n} Selected Books",
        "ctx_manage_cats": "➕ Manage Categories...",
        "ctx_clear_cats": "🧹 Clear All Categories",
        "ctx_pub_type_1": "🏷 Change Publication Type",
        "ctx_pub_type_n": "🏷 Change Type of {n} Selected",
    },
}


STATUS_DISPLAY: Dict[str, Dict[str, str]] = {
    "tr": {"Okunacak": "Okunacak", "Okunuyor": "Okunuyor", "Okundu": "Okundu"},
    "en": {"Okunacak": "To Read", "Okunuyor": "Reading", "Okundu": "Read"},
}

SORT_OPTIONS_BY_LANG: Dict[str, List[Tuple[str, str, bool]]] = {
    "tr": [
        ("Eklenme Tarihi (Yeni)", "added_at", True),
        ("Başlık (A-Z)", "title", False),
        ("Yazar (A-Z)", "author", False),
        ("Puan (Yüksek)", "rating", True),
        ("Sayfa Sayısı", "pages", True),
        ("Dosya Boyutu", "file_size", True),
    ],
    "en": [
        ("Date Added (Newest)", "added_at", True),
        ("Title (A-Z)", "title", False),
        ("Author (A-Z)", "author", False),
        ("Rating (High)", "rating", True),
        ("Page Count", "pages", True),
        ("File Size", "file_size", True),
    ],
}


THEMES = {
    "dark": {
        "bg": "#151922",
        "panel": "#1D2330",
        "card": "#242C3C",
        "card_hover": "#2D374B",
        "card_sel": "#2E4369",
        "accent": "#3B82F6",
        "accent_fg": "#FFFFFF",
        "fg": "#E5E9F0",
        "muted": "#94A3B8",
        "border": "#2F394D",
        "pdf_badge": "#DC2626",
        "epub_badge": "#059669",
        "star": "#F59E0B",
        "input_bg": "#111620",
    },
    "light": {
        "bg": "#F1F5F9",
        "panel": "#FFFFFF",
        "card": "#F8FAFC",
        "card_hover": "#EFF6FF",
        "card_sel": "#DBEAFE",
        "accent": "#2563EB",
        "accent_fg": "#FFFFFF",
        "fg": "#0F172A",
        "muted": "#64748B",
        "border": "#CBD5E1",
        "pdf_badge": "#DC2626",
        "epub_badge": "#059669",
        "star": "#D97706",
        "input_bg": "#FFFFFF",
    },
}


def launch_gui(db: LibraryDB) -> None:
    """masaüstü arayüzünü başlatır."""
    try:
        import tkinter as tk
        from tkinter import filedialog, ttk
    except ImportError as exc:
        print(
            "Hata: Tkinter kurulu değil. Linux'ta 'sudo apt install python3-tk' ile kurabilirsiniz.",
            file=sys.stderr,
        )
        raise SystemExit(1) from exc

    class BisEbookApp(tk.Tk):
        def __init__(self, database: LibraryDB):
            super().__init__()
            self.db = database
            self.extractor = MetadataExtractor(covers_dir=covers_dir_for_db(self.db.db_path))
            self.scanner = LibraryScanner(self.db, self.extractor)

            self.title(f"{APP_NAME} v{APP_VERSION}")
            self.geometry("1340x820")
            self.minsize(1040, 660)

            self.theme_name = load_saved_theme()
            self.lang = load_saved_lang()
            self.view_mode = "grid"  # "grid" veya "list"
            self.books: List[Book] = []
            self.selected_book: Optional[Book] = None
            self.selected_ids: set = set()
            self._last_clicked_id: Optional[int] = None
            self.photo_cache: Dict[str, Any] = {}
            self._last_grid_cols: int = 0
            self._last_canvas_w: int = 0
            self._search_after_id: Optional[str] = None
            self._resize_after_id: Optional[str] = None
            self._save_flash_after_id: Optional[str] = None
            self._toast_after_id: Optional[str] = None
            self._toast_widget: Optional[tk.Frame] = None
            self._update_manifest: Optional[Dict[str, Any]] = None
            self._read_ann_ids: set = load_read_announcements()
            self._card_widgets: Dict[int, Tuple[Any, List[Any]]] = {}
            self.grid_page: int = 0
            self.grid_page_size: int = 36

            # Aktif filtreler
            self.filter_fmt: Optional[str] = None
            self.filter_status: Optional[str] = None
            self.filter_author: Optional[str] = None
            self.filter_category: Optional[str] = None
            self.filter_tag: Optional[str] = None
            self.filter_fav: bool = False
            self.sort_by: str = "added_at"
            self.sort_desc: bool = True

            self.search_placeholder = "Kitap, yazar, kategori ara..."
            self._search_has_placeholder = True
            self.search_var = tk.StringVar(value=self.search_placeholder)
            self.search_var.trace_add("write", self._on_search_change)

            self.withdraw()
            self._close_pyi_splash()
            splash, pb_var, pct_lbl, step_lbl = self._show_loading_splash()

            def set_progress(pct: int, msg: str) -> None:
                pb_var.set(pct)
                pct_lbl.configure(text=f"%{pct}")
                step_lbl.configure(text=msg)
                splash.update()

            try:
                set_progress(15, self._l("Arayüz bileşenleri hazırlanıyor...", "Preparing interface..."))
                self._build_ui()
                set_progress(40, self._l("Tema uygulanıyor...", "Applying theme..."))
                self._apply_theme()
                set_progress(65, self._l("Kategoriler ve filtreler yükleniyor...", "Loading categories and filters..."))
                self._refresh_sidebar()
                set_progress(85, self._l("Kitaplar ve kapaklar hazırlanıyor...", "Loading books and covers..."))
                self.refresh_books()
                set_progress(100, self._l("Kütüphane hazır!", "Library ready!"))
                splash.after(160)
                splash.update()
            finally:
                try:
                    splash.destroy()
                except Exception:
                    pass
                self.deiconify()
                try:
                    self.state("zoomed")
                except Exception:
                    try:
                        self.attributes("-zoomed", True)
                    except Exception:
                        pass
                self.after(2500, lambda: self.on_check_updates(silent=True))

        def _show_loading_splash(self) -> Tuple[Any, Any, Any, Any]:
            c = self.c
            sp = tk.Toplevel(self)
            sp.overrideredirect(True)
            sp.attributes("-topmost", True)
            sp.configure(bg=c["accent"])

            w, h = 460, 185
            sw = sp.winfo_screenwidth()
            sh = sp.winfo_screenheight()
            x = (sw - w) // 2
            y = (sh - h) // 2
            sp.geometry(f"{w}x{h}+{x}+{y}")

            inner = tk.Frame(sp, bg=c["panel"], padx=24, pady=18)
            inner.pack(fill=tk.BOTH, expand=True, padx=2, pady=(5, 2))

            tk.Label(
                inner, text="BIS EBOOK MANAGER", bg=c["panel"], fg="#60A5FA",
                font=("Segoe UI", 9, "bold"), anchor="w"
            ).pack(fill=tk.X)

            tk.Label(
                inner, text=self._l("Kütüphane açılıyor, lütfen bekleyiniz...", "Opening library, please wait..."),
                bg=c["panel"], fg=c["fg"], font=("Segoe UI", 13, "bold"), anchor="w"
            ).pack(fill=tk.X, pady=(6, 14))

            st = ttk.Style(sp)
            try:
                st.theme_use("clam")
            except Exception:
                pass
            st.configure(
                "BisSplash.Horizontal.TProgressbar",
                troughcolor=c["card"],
                background=c["accent"],
                bordercolor=c["border"],
                lightcolor=c["accent"],
                darkcolor=c["accent"],
                thickness=12,
            )

            pb_var = tk.IntVar(value=5)
            pb = ttk.Progressbar(
                inner, orient=tk.HORIZONTAL, mode="determinate",
                maximum=100, variable=pb_var, style="BisSplash.Horizontal.TProgressbar"
            )
            pb.pack(fill=tk.X, pady=(0, 8))

            row = tk.Frame(inner, bg=c["panel"])
            row.pack(fill=tk.X)
            step_lbl = tk.Label(
                row, text=self._l("Başlatılıyor...", "Starting..."), bg=c["panel"], fg=c["muted"],
                font=("Segoe UI", 9), anchor="w"
            )
            step_lbl.pack(side=tk.LEFT)
            pct_lbl = tk.Label(
                row, text="%5", bg=c["panel"], fg="#60A5FA",
                font=("Segoe UI", 9, "bold"), anchor="e"
            )
            pct_lbl.pack(side=tk.RIGHT)

            sp.update()
            return sp, pb_var, pct_lbl, step_lbl

        @staticmethod
        def _close_pyi_splash() -> None:
            try:
                import pyi_splash  # type: ignore
                pyi_splash.close()
            except Exception:
                pass

        @property
        def c(self) -> Dict[str, str]:
            return THEMES[self.theme_name]

        def _t(self, key: str, **kwargs: Any) -> str:
            txt = UI_TEXTS.get(self.lang, UI_TEXTS["tr"]).get(key, UI_TEXTS["tr"].get(key, key))
            return txt.format(**kwargs) if kwargs else txt

        def _l(self, tr_txt: str, en_txt: str) -> str:
            return en_txt if self.lang == "en" else tr_txt

        def _play_popup_sound(self, kind: str = "info") -> None:
            """Popup açıldığında hafif Windows sistem bildirim sesi çalar."""
            try:
                if platform.system() == "Windows":
                    import winsound  # type: ignore
                    tone = {
                        "info": winsound.MB_ICONASTERISK,
                        "warn": winsound.MB_ICONEXCLAMATION,
                        "confirm": winsound.MB_ICONEXCLAMATION,
                        "error": winsound.MB_ICONHAND,
                    }.get(kind, winsound.MB_ICONASTERISK)
                    winsound.MessageBeep(tone)
                else:
                    self.bell()
            except Exception:
                pass

        def _ask_yes_no_cancel(
            self, title: str, message: str, parent: Optional[tk.Misc] = None
        ) -> Optional[bool]:
            """Windows sistem dilinden bağımsız olarak TR (Evet/Hayır/İptal) veya EN (Yes/No/Cancel) gösterir."""
            self._play_popup_sound("confirm")
            c = self.c
            owner = parent if parent is not None else self
            res: Dict[str, Optional[bool]] = {"val": None}
            win = tk.Toplevel(owner)
            win.title(title)
            win.resizable(False, False)
            win.configure(bg=c["panel"])
            win.transient(owner)
            win.grab_set()

            tk.Label(
                win, text=message, bg=c["panel"], fg=c["fg"],
                font=("Segoe UI", 9), justify=tk.LEFT, anchor="w", wraplength=440
            ).pack(fill=tk.X, padx=20, pady=(18, 16))

            bar = tk.Frame(win, bg=c["panel"])
            bar.pack(fill=tk.X, padx=20, pady=(0, 16))

            def pick(v: Optional[bool]) -> None:
                res["val"] = v
                win.destroy()

            tk.Button(
                bar, text=self._l("İptal", "Cancel"), command=lambda: pick(None),
                bg=c["card"], fg=c["fg"], relief=tk.FLAT, padx=14, pady=5,
                cursor="hand2", font=("Segoe UI", 9)
            ).pack(side=tk.RIGHT)
            tk.Button(
                bar, text=self._l("Hayır", "No"), command=lambda: pick(False),
                bg=c["card"], fg=c["fg"], relief=tk.FLAT, padx=14, pady=5,
                cursor="hand2", font=("Segoe UI", 9)
            ).pack(side=tk.RIGHT, padx=(0, 8))
            tk.Button(
                bar, text=self._l("Evet", "Yes"), command=lambda: pick(True),
                bg=c["accent"], fg=c["accent_fg"], relief=tk.FLAT, padx=14, pady=5,
                cursor="hand2", font=("Segoe UI", 9, "bold")
            ).pack(side=tk.RIGHT, padx=(0, 8))

            win.update_idletasks()
            w, h = win.winfo_reqwidth(), win.winfo_reqheight()
            x = (win.winfo_screenwidth() - w) // 2
            y = (win.winfo_screenheight() - h) // 2
            win.geometry(f"{w}x{h}+{x}+{y}")
            win.protocol("WM_DELETE_WINDOW", lambda: pick(None))
            win.wait_window()
            return res["val"]

        def _show_msg(
            self, title: str, message: str, parent: Optional[tk.Misc] = None, kind: str = "info"
        ) -> None:
            """Windows sistem dilinden bağımsız TR (Tamam) / EN (OK) bilgi, uyarı ve hata kutusu."""
            self._play_popup_sound(kind)
            c = self.c
            owner = parent if parent is not None else self
            win = tk.Toplevel(owner)
            win.title(title)
            win.resizable(False, False)
            win.configure(bg=c["panel"])
            win.transient(owner)
            win.grab_set()

            icon_txt = {"info": "ℹ", "warn": "⚠", "error": "✖"}.get(kind, "ℹ")
            icon_col = {"info": "#60A5FA", "warn": "#F59E0B", "error": "#EF4444"}.get(kind, "#60A5FA")

            body = tk.Frame(win, bg=c["panel"])
            body.pack(fill=tk.X, padx=20, pady=(18, 16))
            tk.Label(
                body, text=icon_txt, bg=c["panel"], fg=icon_col,
                font=("Segoe UI", 16, "bold"), padx=6
            ).pack(side=tk.LEFT, anchor="n")
            tk.Label(
                body, text=message, bg=c["panel"], fg=c["fg"],
                font=("Segoe UI", 9), justify=tk.LEFT, anchor="w", wraplength=420
            ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(6, 0))

            bar = tk.Frame(win, bg=c["panel"])
            bar.pack(fill=tk.X, padx=20, pady=(0, 16))
            btn_ok = tk.Button(
                bar, text=self._l("Tamam", "OK"), command=win.destroy,
                bg=c["accent"], fg=c["accent_fg"], relief=tk.FLAT, padx=18, pady=5,
                cursor="hand2", font=("Segoe UI", 9, "bold")
            )
            btn_ok.pack(side=tk.RIGHT)

            win.bind("<Return>", lambda e: win.destroy())
            win.bind("<Escape>", lambda e: win.destroy())
            win.update_idletasks()
            w, h = win.winfo_reqwidth(), win.winfo_reqheight()
            x = (win.winfo_screenwidth() - w) // 2
            y = (win.winfo_screenheight() - h) // 2
            win.geometry(f"{w}x{h}+{x}+{y}")
            btn_ok.focus_set()
            win.wait_window()

        def _ask_yes_no(
            self, title: str, message: str, parent: Optional[tk.Misc] = None
        ) -> bool:
            """Windows sistem dilinden bağımsız TR (Evet/Hayır) / EN (Yes/No) onay kutusu."""
            self._play_popup_sound("confirm")
            c = self.c
            owner = parent if parent is not None else self
            res = {"val": False}
            win = tk.Toplevel(owner)
            win.title(title)
            win.resizable(False, False)
            win.configure(bg=c["panel"])
            win.transient(owner)
            win.grab_set()

            tk.Label(
                win, text=message, bg=c["panel"], fg=c["fg"],
                font=("Segoe UI", 9), justify=tk.LEFT, anchor="w", wraplength=430
            ).pack(fill=tk.X, padx=20, pady=(18, 16))

            bar = tk.Frame(win, bg=c["panel"])
            bar.pack(fill=tk.X, padx=20, pady=(0, 16))

            def pick(v: bool) -> None:
                res["val"] = v
                win.destroy()

            tk.Button(
                bar, text=self._l("Hayır", "No"), command=lambda: pick(False),
                bg=c["card"], fg=c["fg"], relief=tk.FLAT, padx=14, pady=5,
                cursor="hand2", font=("Segoe UI", 9)
            ).pack(side=tk.RIGHT)
            tk.Button(
                bar, text=self._l("Evet", "Yes"), command=lambda: pick(True),
                bg=c["accent"], fg=c["accent_fg"], relief=tk.FLAT, padx=14, pady=5,
                cursor="hand2", font=("Segoe UI", 9, "bold")
            ).pack(side=tk.RIGHT, padx=(0, 8))

            win.bind("<Escape>", lambda e: pick(False))
            win.update_idletasks()
            w, h = win.winfo_reqwidth(), win.winfo_reqheight()
            x = (win.winfo_screenwidth() - w) // 2
            y = (win.winfo_screenheight() - h) // 2
            win.geometry(f"{w}x{h}+{x}+{y}")
            win.protocol("WM_DELETE_WINDOW", lambda: pick(False))
            win.wait_window()
            return res["val"]

        def _status_to_display(self, canonical_status: str) -> str:
            return STATUS_DISPLAY.get(self.lang, STATUS_DISPLAY["tr"]).get(canonical_status, canonical_status)

        def _status_from_display(self, display_status: str) -> str:
            for lang_map in STATUS_DISPLAY.values():
                for canon, disp in lang_map.items():
                    if disp == display_status or canon == display_status:
                        return canon
            return "Okunacak"

        def _pub_type_to_display(self, canonical_type: str) -> str:
            return PUB_TYPE_DISPLAY.get(self.lang, PUB_TYPE_DISPLAY["tr"]).get(canonical_type, canonical_type)

        def _pub_type_from_display(self, display_type: str) -> str:
            for lang_map in PUB_TYPE_DISPLAY.values():
                for canon, disp in lang_map.items():
                    if disp == display_type or canon == display_type:
                        return canon
            return "Kitap"

        # ---------------- UI Kurulumu ----------------
        def _build_ui(self) -> None:
            self.style = ttk.Style(self)
            try:
                self.style.theme_use("clam")
            except Exception:
                pass

            # Üst Araç Çubuğu
            self.toolbar = tk.Frame(self, height=54, padx=12, pady=8)
            self.toolbar.pack(side=tk.TOP, fill=tk.X)

            self.btn_scan = tk.Button(
                self.toolbar, text="📁 Klasör Tara", command=self.on_scan_folder,
                relief=tk.FLAT, padx=12, pady=5, cursor="hand2", font=("Segoe UI", 9, "bold")
            )
            self.btn_scan.pack(side=tk.LEFT, padx=(0, 6))

            self.btn_folders = tk.Button(
                self.toolbar, text="📂 İzlenen Klasörler", command=self.on_manage_folders,
                relief=tk.FLAT, padx=10, pady=5, cursor="hand2", font=("Segoe UI", 9)
            )
            self.btn_folders.pack(side=tk.LEFT, padx=(0, 6))

            self.btn_add_file = tk.Button(
                self.toolbar, text="➕ Kitap Ekle", command=self.on_add_files,
                relief=tk.FLAT, padx=10, pady=5, cursor="hand2", font=("Segoe UI", 9)
            )
            self.btn_add_file.pack(side=tk.LEFT, padx=(0, 12))

            self.search_box = tk.Frame(self.toolbar, highlightthickness=1)
            self.search_box.pack(side=tk.LEFT, padx=(0, 10))

            self.search_icon = tk.Label(
                self.search_box, text="🔍", font=("Segoe UI", 10), padx=6
            )
            self.search_icon.pack(side=tk.LEFT)

            self.search_entry = tk.Entry(
                self.search_box, textvariable=self.search_var, width=28,
                relief=tk.FLAT, bd=0, font=("Segoe UI", 10)
            )
            self.search_entry.pack(side=tk.LEFT, ipady=4)
            self.search_entry.bind("<FocusIn>", self._on_search_focus_in)
            self.search_entry.bind("<FocusOut>", self._on_search_focus_out)

            self.btn_clear_search = tk.Button(
                self.search_box, text="✕", command=self._clear_search,
                relief=tk.FLAT, bd=0, padx=6, cursor="hand2", font=("Segoe UI", 9)
            )
            self.btn_clear_search.pack(side=tk.LEFT)

            self.btn_fulltext = tk.Button(
                self.toolbar, text="🔎 İçerikte Ara", command=self.on_fulltext_search,
                relief=tk.FLAT, padx=10, pady=5, cursor="hand2", font=("Segoe UI", 9)
            )
            self.btn_fulltext.pack(side=tk.LEFT, padx=(0, 10))

            self.sort_var = tk.StringVar(value="Eklenme Tarihi (Yeni)")
            self.sort_map = {
                "Eklenme Tarihi (Yeni)": ("added_at", True),
                "Başlık (A-Z)": ("title", False),
                "Yazar (A-Z)": ("author", False),
                "Puan (Yüksek)": ("rating", True),
                "Sayfa Sayısı": ("pages", True),
                "Dosya Boyutu": ("file_size", True),
            }
            self.sort_combo = ttk.Combobox(
                self.toolbar, textvariable=self.sort_var,
                values=list(self.sort_map.keys()), state="readonly", width=21
            )
            self.sort_combo.pack(side=tk.LEFT, padx=(0, 10))
            self.sort_combo.bind("<<ComboboxSelected>>", self._on_sort_change)

            self.btn_grid = tk.Button(
                self.toolbar, text="▦ Raf", command=lambda: self.set_view_mode("grid"),
                relief=tk.FLAT, padx=10, pady=5, cursor="hand2", font=("Segoe UI", 9)
            )
            self.btn_grid.pack(side=tk.LEFT, padx=(0, 4))

            self.btn_list = tk.Button(
                self.toolbar, text="☰ Liste", command=lambda: self.set_view_mode("list"),
                relief=tk.FLAT, padx=10, pady=5, cursor="hand2", font=("Segoe UI", 9)
            )
            self.btn_list.pack(side=tk.LEFT, padx=(0, 12))

            # Sağ araç çubuğu butonları
            self.btn_lang = tk.Button(
                self.toolbar, text="🌐 EN", command=self.toggle_language,
                relief=tk.FLAT, padx=8, pady=5, cursor="hand2", font=("Segoe UI", 9, "bold")
            )
            self.btn_lang.pack(side=tk.RIGHT, padx=(4, 0))

            self.btn_tools = tk.Button(
                self.toolbar, text="⚙ Araçlar ▾", command=self._show_tools_menu,
                relief=tk.FLAT, padx=10, pady=5, cursor="hand2", font=("Segoe UI", 9)
            )
            self.btn_tools.pack(side=tk.RIGHT, padx=(4, 0))

            self.btn_inbox = tk.Button(
                self.toolbar, text="✉", command=self.on_open_inbox,
                relief=tk.FLAT, padx=10, pady=2, cursor="hand2", font=("Segoe UI Emoji", 12)
            )
            self.btn_inbox.pack(side=tk.RIGHT, padx=(4, 0))

            # Ana 3 Sütunlu PanedWindow
            self.paned = tk.PanedWindow(self, orient=tk.HORIZONTAL, sashwidth=4, bd=0)
            self.paned.pack(side=tk.TOP, fill=tk.BOTH, expand=True)

            # 1) Sol Kenar Çubuğu (Filtre Ağacı)
            self.left_panel = tk.Frame(self.paned, width=250)
            self.paned.add(self.left_panel, minsize=250, width=250, stretch="never")

            self.nav_header = tk.Frame(self.left_panel)
            self.nav_header.pack(fill=tk.X, padx=8, pady=(8, 4))
            self.lbl_nav = tk.Label(
                self.nav_header, text="KÜTÜPHANE", anchor="w",
                font=("Segoe UI", 9, "bold"), padx=4
            )
            self.lbl_nav.pack(side=tk.LEFT, fill=tk.X, expand=True)
            self.btn_cat_mgr = tk.Button(
                self.nav_header, text="+ Kategori", command=self.on_manage_categories,
                relief=tk.FLAT, padx=8, pady=2, cursor="hand2", font=("Segoe UI", 8, "bold")
            )
            self.btn_cat_mgr.pack(side=tk.RIGHT)

            self.nav_tree = ttk.Treeview(self.left_panel, show="tree", selectmode="browse")
            self.nav_tree.pack(fill=tk.BOTH, expand=True, padx=6, pady=(0, 8))
            self.nav_tree.bind("<<TreeviewSelect>>", self._on_nav_select)

            # 2) Orta İçerik Alanı (Raf / Liste)
            self.center_panel = tk.Frame(self.paned)
            self.paned.add(self.center_panel, minsize=560, stretch="always")

            # Grid (Kapak Rafı) Container
            self.grid_frame = tk.Frame(self.center_panel)

            # Alt sayfalama çubuğu: Başa / Önceki / (1-36)(37-72)...(son) / Sonraki / Sona
            self.pager_bar = tk.Frame(self.grid_frame, height=38, padx=8, pady=5)
            self.pager_bar.pack(side=tk.BOTTOM, fill=tk.X)

            self.btn_first_page = tk.Button(
                self.pager_bar, text="⏮ Başa", command=self._first_grid_page,
                relief=tk.FLAT, padx=8, pady=2, cursor="hand2", font=("Segoe UI", 8, "bold")
            )
            self.btn_first_page.pack(side=tk.LEFT, padx=(0, 4))

            self.btn_prev_page = tk.Button(
                self.pager_bar, text="◀ Önceki", command=self._prev_grid_page,
                relief=tk.FLAT, padx=8, pady=2, cursor="hand2", font=("Segoe UI", 8, "bold")
            )
            self.btn_prev_page.pack(side=tk.LEFT, padx=(0, 6))

            self.btn_last_page = tk.Button(
                self.pager_bar, text="Sona ⏭", command=self._last_grid_page,
                relief=tk.FLAT, padx=8, pady=2, cursor="hand2", font=("Segoe UI", 8, "bold")
            )
            self.btn_last_page.pack(side=tk.RIGHT, padx=(4, 0))

            self.btn_next_page = tk.Button(
                self.pager_bar, text="Sonraki ▶", command=self._next_grid_page,
                relief=tk.FLAT, padx=8, pady=2, cursor="hand2", font=("Segoe UI", 8, "bold")
            )
            self.btn_next_page.pack(side=tk.RIGHT, padx=(6, 0))

            self.page_btns_frame = tk.Frame(self.pager_bar)
            self.page_btns_frame.pack(side=tk.LEFT, expand=True)

            self.grid_canvas = tk.Canvas(self.grid_frame, highlightthickness=0, bd=0, cursor="arrow")
            self.grid_scroll = ttk.Scrollbar(
                self.grid_frame, orient=tk.VERTICAL, command=self.grid_canvas.yview
            )
            self.grid_canvas.configure(yscrollcommand=self.grid_scroll.set)
            self.grid_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
            self.grid_scroll.pack(side=tk.RIGHT, fill=tk.Y)

            self.grid_canvas.bind("<Configure>", self._on_grid_resize)
            self.grid_canvas.bind("<Button-1>", self._on_canvas_bg_click)
            self.grid_canvas.bind_all("<MouseWheel>", self._on_mousewheel)

            # Liste (Tablo) Container
            self.list_frame = tk.Frame(self.center_panel)
            cols = ("title", "author", "fmt", "pages", "size", "rating", "status", "tags")
            self.book_tree = ttk.Treeview(
                self.list_frame, columns=cols, show="headings", selectmode="extended"
            )
            headers = {
                "title": ("Başlık", 240),
                "author": ("Yazar", 150),
                "fmt": ("Format", 65),
                "pages": ("Sayfa", 60),
                "size": ("Boyut", 75),
                "rating": ("Puan", 70),
                "status": ("Durum", 85),
                "tags": ("Etiketler", 140),
            }
            for col, (text, width) in headers.items():
                self.book_tree.heading(col, text=text)
                self.book_tree.column(col, width=width, anchor="w")

            list_scroll = ttk.Scrollbar(
                self.list_frame, orient=tk.VERTICAL, command=self.book_tree.yview
            )
            self.book_tree.configure(yscrollcommand=list_scroll.set)
            self.book_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
            list_scroll.pack(side=tk.RIGHT, fill=tk.Y)
            self.book_tree.bind("<<TreeviewSelect>>", self._on_list_select)
            self.book_tree.bind("<Double-1>", lambda e: self.on_open_book())
            self.book_tree.bind("<Button-3>", self._on_list_right_click)
            self.bind("<Delete>", self._on_delete_key)
            self.bind("<Control-a>", self._on_select_all_key)
            self.bind("<Control-A>", self._on_select_all_key)

            # 3) Sağ Detay & Meta Veri Düzenleyici Paneli
            self.right_panel = tk.Frame(self.paned, width=275)
            self.paned.add(self.right_panel, minsize=240, width=275, stretch="never")

            self.right_panel.pack_propagate(False)
            self.detail_canvas = tk.Canvas(self.right_panel, width=255, highlightthickness=0, bd=0)
            self.detail_scroll = ttk.Scrollbar(
                self.right_panel, orient=tk.VERTICAL, command=self.detail_canvas.yview
            )
            self.detail_inner = tk.Frame(self.detail_canvas, padx=14, pady=12)
            self.detail_win = self.detail_canvas.create_window(
                (0, 0), window=self.detail_inner, anchor="nw"
            )
            self.detail_canvas.configure(yscrollcommand=self.detail_scroll.set)
            self.detail_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
            self.detail_scroll.pack(side=tk.RIGHT, fill=tk.Y)
            self.detail_inner.bind(
                "<Configure>",
                lambda e: self.detail_canvas.configure(scrollregion=self.detail_canvas.bbox("all")),
            )
            self.detail_canvas.bind(
                "<Configure>",
                lambda e: self.detail_canvas.itemconfigure(self.detail_win, width=e.width),
            )

            self._build_detail_panel()

            # Alt Durum Çubuğu
            self.statusbar = tk.Frame(self, height=28, padx=12)
            self.statusbar.pack(side=tk.BOTTOM, fill=tk.X)
            self.status_lbl = tk.Label(self.statusbar, text="Hazır", anchor="w", font=("Segoe UI", 9))
            self.status_lbl.pack(side=tk.LEFT, fill=tk.X, expand=True)

            self.set_view_mode("grid")

        def _build_detail_panel(self) -> None:
            p = self.detail_inner
            self.cover_box = tk.Frame(p, width=160, height=215)
            self.cover_box.pack(pady=(0, 10))
            self.cover_box.pack_propagate(False)
            self.cover_preview = tk.Label(self.cover_box, text="Kitap Seçilmedi")
            self.cover_preview.pack(fill=tk.BOTH, expand=True)

            # Hızlı işlem butonları
            act_row = tk.Frame(p)
            act_row.pack(fill=tk.X, pady=(0, 10))
            self.btn_open = tk.Button(
                act_row, text="📖 Aç", command=self.on_open_book,
                relief=tk.FLAT, padx=10, pady=5, cursor="hand2", font=("Segoe UI", 9, "bold")
            )
            self.btn_open.pack(side=tk.LEFT, expand=True, fill=tk.X, padx=(0, 4))

            self.btn_preview = tk.Button(
                act_row, text="👁 Dahili Oku", command=self.on_builtin_reader,
                relief=tk.FLAT, padx=10, pady=5, cursor="hand2", font=("Segoe UI", 9)
            )
            self.btn_preview.pack(side=tk.LEFT, expand=True, fill=tk.X, padx=(0, 4))

            self.btn_folder = tk.Button(
                act_row, text="📂", command=self.on_open_folder,
                relief=tk.FLAT, padx=8, pady=5, cursor="hand2", font=("Segoe UI", 9)
            )
            self.btn_folder.pack(side=tk.LEFT)

            top_save_row = tk.Frame(p)
            top_save_row.pack(fill=tk.X, pady=(0, 8))
            self.btn_save_top = tk.Button(
                top_save_row, text="💾 Kaydet", command=self.on_save_book,
                relief=tk.FLAT, padx=10, pady=5, cursor="hand2", font=("Segoe UI", 9, "bold")
            )
            self.btn_save_top.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 4))

            self.btn_apa7 = tk.Button(
                top_save_row, text="📚 APA 7", command=self.on_apa7_citation,
                relief=tk.FLAT, padx=10, pady=5, cursor="hand2", font=("Segoe UI", 9)
            )
            self.btn_apa7.pack(side=tk.LEFT, fill=tk.X, expand=True)

            # Meta veri form alanları
            self.detail_vars: Dict[str, tk.Variable] = {
                "pub_type": tk.StringVar(value="Kitap"),
                "title": tk.StringVar(),
                "author": tk.StringVar(),
                "translator": tk.StringVar(),
                "publisher": tk.StringVar(),
                "year": tk.StringVar(),
                "series": tk.StringVar(),
                "category": tk.StringVar(),
                "isbn": tk.StringVar(),
                "tags": tk.StringVar(),
                "status": tk.StringVar(value="Okunacak"),
                "rating": tk.IntVar(value=0),
                "favorite": tk.IntVar(value=0),
            }
            self.detail_labels: List[tk.Label] = []
            self.detail_label_map: Dict[str, tk.Label] = {}
            self.detail_entries: List[tk.Widget] = []

            def add_field(label_text: str, key: str) -> None:
                lbl = tk.Label(p, text=label_text, anchor="w", font=("Segoe UI", 8, "bold"))
                lbl.pack(fill=tk.X, pady=(6, 1))
                self.detail_labels.append(lbl)
                self.detail_label_map[key] = lbl
                ent = tk.Entry(p, textvariable=self.detail_vars[key], relief=tk.FLAT, font=("Segoe UI", 9))
                ent.pack(fill=tk.X, ipady=3)
                self.detail_entries.append(ent)

            lbl_pt = tk.Label(p, text="Yayın Türü", anchor="w", font=("Segoe UI", 8, "bold"))
            lbl_pt.pack(fill=tk.X, pady=(4, 1))
            self.detail_labels.append(lbl_pt)
            self.detail_label_map["pub_type"] = lbl_pt
            self.pub_type_combo = ttk.Combobox(
                p, textvariable=self.detail_vars["pub_type"], values=[], state="readonly"
            )
            self.pub_type_combo.pack(fill=tk.X)

            add_field("Başlık", "title")
            add_field("Yazar", "author")
            add_field("Çevirmen", "translator")

            lbl_cat = tk.Label(p, text="Kategoriler (birden fazla seçilebilir)", anchor="w", font=("Segoe UI", 8, "bold"))
            lbl_cat.pack(fill=tk.X, pady=(6, 1))
            self.detail_labels.append(lbl_cat)
            self.detail_label_map["categories"] = lbl_cat
            cat_row = tk.Frame(p)
            cat_row.pack(fill=tk.X)
            self.category_entry = tk.Entry(
                cat_row, textvariable=self.detail_vars["category"], relief=tk.FLAT, font=("Segoe UI", 9)
            )
            self.category_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=3, padx=(0, 4))
            self.detail_entries.append(self.category_entry)
            self.btn_pick_cats = tk.Button(
                cat_row, text="☑ Seç", command=self.on_pick_book_categories,
                relief=tk.FLAT, padx=8, pady=2, cursor="hand2", font=("Segoe UI", 8, "bold")
            )
            self.btn_pick_cats.pack(side=tk.RIGHT)
            add_field("Yayınevi", "publisher")
            add_field("Yıl", "year")
            add_field("Seri", "series")
            add_field("ISBN", "isbn")
            add_field("Etiketler (virgülle)", "tags")

            # Durum + Puan + Favori
            lbl_st = tk.Label(p, text="Okuma Durumu & Puan", anchor="w", font=("Segoe UI", 8, "bold"))
            lbl_st.pack(fill=tk.X, pady=(8, 2))
            self.detail_labels.append(lbl_st)
            self.detail_label_map["status_rating"] = lbl_st

            row_meta = tk.Frame(p)
            row_meta.pack(fill=tk.X)
            self.status_combo = ttk.Combobox(
                row_meta, textvariable=self.detail_vars["status"],
                values=READING_STATUSES, state="readonly", width=13
            )
            self.status_combo.pack(side=tk.LEFT, padx=(0, 6))

            self.rating_combo = ttk.Combobox(
                row_meta, textvariable=self.detail_vars["rating"],
                values=[0, 1, 2, 3, 4, 5], state="readonly", width=4
            )
            self.rating_combo.pack(side=tk.LEFT, padx=(0, 6))

            self.fav_check = tk.Checkbutton(
                row_meta, text="★ Favori", variable=self.detail_vars["favorite"],
                font=("Segoe UI", 9), cursor="hand2"
            )
            self.fav_check.pack(side=tk.LEFT)

            # Notlar / Açıklama
            lbl_notes = tk.Label(p, text="Notlar / Özet", anchor="w", font=("Segoe UI", 8, "bold"))
            lbl_notes.pack(fill=tk.X, pady=(8, 2))
            self.detail_labels.append(lbl_notes)
            self.detail_label_map["notes"] = lbl_notes

            self.notes_text = tk.Text(p, height=5, wrap=tk.WORD, relief=tk.FLAT, font=("Segoe UI", 9))
            self.notes_text.pack(fill=tk.X)
            self.detail_entries.append(self.notes_text)

            self.file_info_lbl = tk.Label(
                p, text="", anchor="w", justify=tk.LEFT, wraplength=235, font=("Segoe UI", 8)
            )
            self.file_info_lbl.pack(fill=tk.X, pady=(8, 8))

            # Kaydet & Sil
            btn_row = tk.Frame(p)
            btn_row.pack(fill=tk.X, pady=(4, 10))
            self.btn_save = tk.Button(
                btn_row, text="💾 Kaydet", command=self.on_save_book,
                relief=tk.FLAT, padx=12, pady=6, cursor="hand2", font=("Segoe UI", 9, "bold")
            )
            self.btn_save.pack(side=tk.LEFT, expand=True, fill=tk.X, padx=(0, 6))

            self.btn_delete = tk.Button(
                btn_row, text="🗑 Kaldır", command=self.on_delete_book,
                relief=tk.FLAT, padx=10, pady=6, cursor="hand2", font=("Segoe UI", 9)
            )
            self.btn_delete.pack(side=tk.LEFT)

        # ---------------- Tema ----------------
        def _apply_theme(self) -> None:
            c = self.c
            self.configure(bg=c["bg"])
            self.toolbar.configure(bg=c["panel"])
            self.paned.configure(bg=c["border"])
            self.left_panel.configure(bg=c["panel"])
            self.nav_header.configure(bg=c["panel"])
            self.lbl_nav.configure(bg=c["panel"], fg=c["muted"])
            self.center_panel.configure(bg=c["bg"])
            self.grid_frame.configure(bg=c["bg"])
            self.grid_canvas.configure(bg=c["bg"])
            self.pager_bar.configure(bg=c["panel"])
            self.page_btns_frame.configure(bg=c["panel"])
            self.list_frame.configure(bg=c["bg"])
            self.right_panel.configure(bg=c["panel"])
            self.detail_canvas.configure(bg=c["panel"])
            self.detail_inner.configure(bg=c["panel"])
            self.statusbar.configure(bg=c["panel"])
            self.status_lbl.configure(bg=c["panel"], fg=c["muted"])
            self.cover_box.configure(bg=c["card"])
            self.cover_preview.configure(bg=c["card"], fg=c["muted"])
            self.file_info_lbl.configure(bg=c["panel"], fg=c["muted"])

            self.search_box.configure(
                bg=c["input_bg"],
                highlightbackground=c["border"],
                highlightcolor=c["accent"],
            )
            self.search_icon.configure(bg=c["input_bg"], fg=c["muted"])
            self.btn_clear_search.configure(
                bg=c["input_bg"], fg=c["muted"],
                activebackground=c["input_bg"], activeforeground=c["fg"],
            )
            self.search_entry.configure(
                bg=c["input_bg"],
                fg=c["muted"] if self._search_has_placeholder else c["fg"],
                insertbackground=c["fg"],
            )

            for btn in (
                self.btn_folders, self.btn_add_file, self.btn_fulltext, self.btn_grid, self.btn_list,
                self.btn_lang, self.btn_tools, self.btn_inbox,
                self.btn_preview, self.btn_folder, self.btn_apa7, self.btn_delete, self.btn_pick_cats, self.btn_first_page, self.btn_prev_page, self.btn_next_page, self.btn_last_page,
            ):
                btn.configure(bg=c["card"], fg=c["fg"], activebackground=c["card_hover"], activeforeground=c["fg"])

            for btn in (self.btn_scan, self.btn_open, self.btn_save, self.btn_save_top, self.btn_cat_mgr):
                btn.configure(bg=c["accent"], fg=c["accent_fg"], activebackground=c["accent"], activeforeground=c["accent_fg"])

            for lbl in self.detail_labels:
                lbl.configure(bg=c["panel"], fg=c["muted"])
            for ent in self.detail_entries:
                ent.configure(bg=c["input_bg"], fg=c["fg"], insertbackground=c["fg"])

            self.fav_check.configure(
                bg=c["panel"], fg=c["star"], selectcolor=c["input_bg"],
                activebackground=c["panel"], activeforeground=c["star"]
            )

            for child in self.detail_inner.winfo_children():
                if isinstance(child, tk.Frame):
                    child.configure(bg=c["panel"])

            self.style.configure(
                "Treeview",
                background=c["panel"],
                foreground=c["fg"],
                fieldbackground=c["panel"],
                borderwidth=0,
                rowheight=26,
                font=("Segoe UI", 9),
            )
            self.style.configure(
                "Treeview.Heading",
                background=c["card"],
                foreground=c["fg"],
                relief="flat",
                font=("Segoe UI", 9, "bold"),
            )
            self.style.map("Treeview", background=[("selected", c["accent"])])
            self._apply_language()
            self._refresh_inbox_badge()

        def set_theme(self, theme_name: str) -> None:
            if theme_name not in THEMES or theme_name == self.theme_name:
                return
            self.theme_name = theme_name
            save_theme(theme_name)
            self._apply_theme()
            self._render_current_view()

        def toggle_language(self) -> None:
            self.lang = "en" if self.lang == "tr" else "tr"
            save_lang(self.lang)
            self._apply_language()
            self.refresh_all(reset_scroll=False)

        def _show_tools_menu(self) -> None:
            c = self.c
            menu = tk.Menu(
                self, tearoff=0, bg=c["panel"], fg=c["fg"],
                activebackground=c["accent"], activeforeground=c["accent_fg"],
                font=("Segoe UI", 9)
            )
            menu.add_command(label=self._t("database"), command=self.on_change_database)
            menu.add_command(label=self._t("clean_missing"), command=self.on_cleanup)
            menu.add_separator()
            menu.add_command(
                label=self._l("⬇ Dışa Aktar (CSV / JSON)", "⬇ Export (CSV / JSON)"),
                command=self.on_export,
            )
            menu.add_command(
                label=self._l("⬆ İçeri Aktar (CSV / JSON)", "⬆ Import (CSV / JSON)"),
                command=self.on_import,
            )
            menu.add_separator()
            theme_menu = tk.Menu(
                menu, tearoff=0, bg=c["panel"], fg=c["fg"],
                activebackground=c["accent"], activeforeground=c["accent_fg"],
                font=("Segoe UI", 9)
            )
            dark_mark = "✓ " if self.theme_name == "dark" else "   "
            light_mark = "✓ " if self.theme_name == "light" else "   "
            theme_menu.add_command(
                label=f"{dark_mark}🌙 " + self._l("Koyu Tema", "Dark Theme"),
                command=lambda: self.set_theme("dark"),
            )
            theme_menu.add_command(
                label=f"{light_mark}☀ " + self._l("Açık Tema", "Light Theme"),
                command=lambda: self.set_theme("light"),
            )
            menu.add_cascade(label=self._l("🎨 Tema", "🎨 Theme"), menu=theme_menu)
            menu.add_separator()
            menu.add_command(
                label=self._l("🖥 Masaüstüne Kısayol Oluştur", "🖥 Create Desktop Shortcut"),
                command=self.on_create_desktop_shortcut,
            )
            menu.add_command(
                label=self._l("🔄 Güncellemeleri Denetle", "🔄 Check for Updates"),
                command=lambda: self.on_check_updates(silent=False),
            )
            menu.add_command(
                label=self._l("🛒 Microsoft Store Sayfası", "🛒 Microsoft Store Page"),
                command=open_microsoft_store,
            )
            x = self.btn_tools.winfo_rootx()
            y = self.btn_tools.winfo_rooty() + self.btn_tools.winfo_height() + 2
            try:
                menu.tk_popup(x, y)
            finally:
                menu.grab_release()

        def on_create_desktop_shortcut(self) -> None:
            try:
                lnk_path = create_desktop_shortcut("Bis Ebook Manager")
                self._show_toast(
                    self._l("✔  Masaüstü kısayolu oluşturuldu", "✔  Desktop shortcut created")
                )
                self._show_msg(
                    self._l("Kısayol Oluşturuldu", "Shortcut Created"),
                    self._l(
                        f"Masaüstüne 'Bis Ebook Manager' kısayolu oluşturuldu:\n{lnk_path}",
                        f"Created 'Bis Ebook Manager' shortcut on Desktop:\n{lnk_path}",
                    ),
                )
            except Exception as exc:
                self._show_msg(
                    self._l("Kısayol Hatası", "Shortcut Error"),
                    self._l(
                        f"Masaüstü kısayolu oluşturulamadı:\n{exc}",
                        f"Could not create desktop shortcut:\n{exc}",
                    ),
                    kind="error",
                )

        def on_check_updates(self, silent: bool = False) -> None:
            def worker() -> None:
                info = fetch_update_manifest()
                self.after(0, lambda: self._handle_update_result(info, silent))
            threading.Thread(target=worker, daemon=True).start()

        def _has_update_available(self) -> bool:
            if not self._update_manifest:
                return False
            rv = str(self._update_manifest.get("version", ""))
            return bool(rv and is_newer_version(rv, APP_VERSION))

        def _unread_announcements(self) -> List[Dict[str, str]]:
            if not self._update_manifest:
                return []
            anns = self._update_manifest.get("announcements") or []
            return [a for a in anns if a.get("id") not in self._read_ann_ids]

        def _refresh_inbox_badge(self) -> None:
            if not hasattr(self, "btn_inbox"):
                return
            c = self.c
            has_upd = self._has_update_available()
            unread_cnt = len(self._unread_announcements())
            if has_upd or unread_cnt > 0:
                self.btn_inbox.configure(
                    text="📩 !",
                    bg="#D97706",
                    fg="#FFFFFF",
                    activebackground="#B45309",
                    activeforeground="#FFFFFF",
                )
            else:
                self.btn_inbox.configure(
                    text="✉",
                    bg=c["card"],
                    fg=c["fg"],
                    activebackground=c["card_hover"],
                    activeforeground=c["fg"],
                )

        def _handle_update_result(self, info: Optional[Dict[str, Any]], silent: bool) -> None:
            if not info:
                if not silent:
                    self._show_msg(
                        self._l("Güncelleme Kontrolü", "Update Check"),
                        self._l(
                            "Güncelleme sunucusuna ulaşılamadı. İnternet bağlantınızı kontrol edin.",
                            "Could not reach the update server. Please check your internet connection.",
                        ),
                        kind="warn",
                    )
                return

            self._update_manifest = info
            self._refresh_inbox_badge()

            if not silent:
                if self._has_update_available() or self._unread_announcements():
                    self.on_open_inbox()
                else:
                    self._show_msg(
                        self._l("Program Güncel", "Up to Date"),
                        self._l(
                            f"En güncel sürümü kullanıyorsunuz (v{APP_VERSION}).",
                            f"You are already using the latest version (v{APP_VERSION}).",
                        ),
                    )

        def on_open_inbox(self) -> None:
            c = self.c
            dlg = tk.Toplevel(self)
            dlg.title(self._l("Bildirimler ve Duyurular", "Notifications & Announcements"))
            dlg.geometry("540x460")
            dlg.minsize(480, 380)
            dlg.configure(bg=c["panel"])
            dlg.transient(self)

            # Alt çubuk: Yenile, Microsoft Store ve Kapat
            bot = tk.Frame(dlg, bg=c["panel"], padx=16, pady=10)
            bot.pack(side=tk.BOTTOM, fill=tk.X)

            body_wrap = tk.Frame(dlg, bg=c["panel"], padx=16, pady=12)
            body_wrap.pack(side=tk.TOP, fill=tk.BOTH, expand=True)

            cv = tk.Canvas(body_wrap, bg=c["panel"], highlightthickness=0, bd=0)
            scr = ttk.Scrollbar(body_wrap, orient=tk.VERTICAL, command=cv.yview)
            inner = tk.Frame(cv, bg=c["panel"])
            wid = cv.create_window((0, 0), window=inner, anchor="nw")
            cv.configure(yscrollcommand=scr.set)
            cv.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
            scr.pack(side=tk.RIGHT, fill=tk.Y)
            inner.bind("<Configure>", lambda e: cv.configure(scrollregion=cv.bbox("all")))
            cv.bind("<Configure>", lambda e: cv.itemconfigure(wid, width=e.width))

            def render_inbox() -> None:
                for w in inner.winfo_children():
                    w.destroy()

                in_store = is_ms_store_install()

                # 1. Yeni güncelleme kartı
                if self._has_update_available() and self._update_manifest:
                    info = self._update_manifest
                    upd_notes = (
                        (info.get("notes_en") or info.get("notes"))
                        if self.lang == "en"
                        else (info.get("notes") or info.get("notes_en"))
                    )
                    upd_card = tk.Frame(
                        inner, bg="#1E3A5F", highlightthickness=1, highlightbackground="#3B82F6",
                        padx=14, pady=12
                    )
                    upd_card.pack(fill=tk.X, pady=(0, 12))
                    tk.Label(
                        upd_card,
                        text=self._l(
                            f"🔔 Yeni bir güncelleme var! (v{info['version']})",
                            f"🔔 New update available! (v{info['version']})",
                        ),
                        bg="#1E3A5F", fg="#FFFFFF", font=("Segoe UI", 10, "bold"), anchor="w"
                    ).pack(fill=tk.X)
                    if upd_notes:
                        tk.Label(
                            upd_card, text=upd_notes, bg="#1E3A5F", fg="#DBEAFE",
                            font=("Segoe UI", 9), justify=tk.LEFT, anchor="w", wraplength=440
                        ).pack(fill=tk.X, pady=(4, 8))
                    upd_btns = tk.Frame(upd_card, bg="#1E3A5F")
                    upd_btns.pack(fill=tk.X, pady=(2, 0))
                    if in_store:
                        tk.Button(
                            upd_btns,
                            text=self._l("🛒 Microsoft Store'dan Güncelle", "🛒 Update via Microsoft Store"),
                            command=lambda: (dlg.destroy(), open_microsoft_store()),
                            bg="#2563EB", fg="#FFFFFF", activebackground="#1D4ED8", activeforeground="#FFFFFF",
                            relief=tk.FLAT, padx=14, pady=6, cursor="hand2", font=("Segoe UI", 9, "bold")
                        ).pack(side=tk.LEFT)
                    elif info.get("url"):
                        tk.Button(
                            upd_btns,
                            text=self._l("⬇ Portable Güncelle", "⬇ Portable Update"),
                            command=lambda m=info: (dlg.destroy(), self._download_and_apply_update(m)),
                            bg="#2563EB", fg="#FFFFFF", activebackground="#1D4ED8", activeforeground="#FFFFFF",
                            relief=tk.FLAT, padx=14, pady=6, cursor="hand2", font=("Segoe UI", 9, "bold")
                        ).pack(side=tk.LEFT)
                else:
                    tk.Label(
                        inner,
                        text=self._l(
                            f"✔ Programınız güncel (v{APP_VERSION})",
                            f"✔ Your app is up to date (v{APP_VERSION})",
                        ),
                        bg=c["card"], fg="#34D399" if self.theme_name == "dark" else "#059669",
                        font=("Segoe UI", 9, "bold"), anchor="w", padx=12, pady=8
                    ).pack(fill=tk.X, pady=(0, 12))

                # 2. Duyurular listesi
                tk.Label(
                    inner, text=self._l("DUYURULAR", "ANNOUNCEMENTS"),
                    bg=c["panel"], fg=c["muted"], font=("Segoe UI", 8, "bold"), anchor="w"
                ).pack(fill=tk.X, pady=(0, 6))

                anns = (self._update_manifest or {}).get("announcements") or []
                if not anns:
                    tk.Label(
                        inner,
                        text=self._l("Henüz yeni bir duyuru yok.", "No announcements yet."),
                        bg=c["panel"], fg=c["muted"], font=("Segoe UI", 9), anchor="w", pady=10
                    ).pack(fill=tk.X)
                else:
                    newly_read = False
                    for a in anns:
                        is_new = a.get("id") not in self._read_ann_ids
                        card = tk.Frame(
                            inner, bg=c["card"], highlightthickness=1,
                            highlightbackground="#D97706" if is_new else c["border"],
                            padx=12, pady=10
                        )
                        card.pack(fill=tk.X, pady=(0, 8))
                        head = tk.Frame(card, bg=c["card"])
                        head.pack(fill=tk.X)
                        a_title = (a.get("title_en") or a.get("title")) if self.lang == "en" else (a.get("title") or a.get("title_en"))
                        a_msg = (a.get("message_en") or a.get("message")) if self.lang == "en" else (a.get("message") or a.get("message_en"))
                        tk.Label(
                            head, text=a_title or self._l("Duyuru", "Announcement"),
                            bg=c["card"], fg=c["fg"], font=("Segoe UI", 9, "bold"), anchor="w"
                        ).pack(side=tk.LEFT)
                        if is_new:
                            tk.Label(
                                head, text=self._l("YENİ", "NEW"),
                                bg="#D97706", fg="#FFFFFF", font=("Segoe UI", 7, "bold"), padx=5, pady=1
                            ).pack(side=tk.LEFT, padx=(6, 0))
                        if a.get("date"):
                            tk.Label(
                                head, text=a["date"], bg=c["card"], fg=c["muted"],
                                font=("Segoe UI", 8)
                            ).pack(side=tk.RIGHT)
                        if a_msg:
                            tk.Label(
                                card, text=a_msg, bg=c["card"], fg=c["muted"],
                                font=("Segoe UI", 9), justify=tk.LEFT, anchor="w", wraplength=445
                            ).pack(fill=tk.X, pady=(5, 0))
                        if is_new and a.get("id"):
                            self._read_ann_ids.add(a["id"])
                            newly_read = True
                    if newly_read:
                        save_read_announcements(self._read_ann_ids)
                        self._refresh_inbox_badge()

            def refresh_now() -> None:
                def w() -> None:
                    info = fetch_update_manifest()
                    def done() -> None:
                        if info:
                            self._update_manifest = info
                            self._refresh_inbox_badge()
                        if dlg.winfo_exists():
                            render_inbox()
                    self.after(0, done)
                threading.Thread(target=w, daemon=True).start()

            tk.Button(
                bot, text=self._l("🔄 Sunucudan Yenile", "🔄 Refresh"), command=refresh_now,
                bg=c["card"], fg=c["fg"], relief=tk.FLAT, padx=12, pady=5,
                cursor="hand2", font=("Segoe UI", 9)
            ).pack(side=tk.LEFT, padx=(0, 6))
            tk.Button(
                bot, text=self._l("🛒 Microsoft Store'da Kontrol Et", "🛒 Check in Microsoft Store"),
                command=open_microsoft_store,
                bg=c["card"], fg=c["fg"], relief=tk.FLAT, padx=12, pady=5,
                cursor="hand2", font=("Segoe UI", 9)
            ).pack(side=tk.LEFT)
            tk.Button(
                bot, text=self._l("Kapat", "Close"), command=dlg.destroy,
                bg=c["accent"], fg=c["accent_fg"], relief=tk.FLAT, padx=14, pady=5,
                cursor="hand2", font=("Segoe UI", 9, "bold")
            ).pack(side=tk.RIGHT)

            render_inbox()
            if self._update_manifest is None:
                refresh_now()

            dlg.update_idletasks()
            dlg.geometry(f"540x460+{(dlg.winfo_screenwidth() - 540) // 2}+{(dlg.winfo_screenheight() - 460) // 2}")

        def _download_and_apply_update(self, info: Dict[str, str]) -> None:
            if is_ms_store_install() or not info.get("url"):
                open_microsoft_store()
                return

            c = self.c
            pwin = tk.Toplevel(self)
            pwin.title(self._l("Güncelleme İndiriliyor...", "Downloading Update..."))
            pwin.geometry("460x165")
            pwin.resizable(False, False)
            pwin.configure(bg=c["panel"])
            pwin.transient(self)
            pwin.grab_set()
            pwin.update_idletasks()
            pwin.geometry(f"460x165+{(pwin.winfo_screenwidth() - 460) // 2}+{(pwin.winfo_screenheight() - 165) // 2}")

            lbl = tk.Label(
                pwin,
                text=self._l(f"v{info['version']} indiriliyor...", f"Downloading v{info['version']}..."),
                bg=c["panel"], fg=c["fg"], font=("Segoe UI", 10, "bold"), anchor="w"
            )
            lbl.pack(fill=tk.X, padx=18, pady=(18, 6))

            pb_var = tk.DoubleVar(value=0.0)
            ttk.Progressbar(
                pwin, orient=tk.HORIZONTAL, mode="determinate",
                maximum=100.0, variable=pb_var, style="BisSplash.Horizontal.TProgressbar"
            ).pack(fill=tk.X, padx=18, pady=(0, 8))

            sub_lbl = tk.Label(
                pwin, text="%0", bg=c["panel"], fg="#60A5FA",
                font=("Segoe UI", 9, "bold"), anchor="w"
            )
            sub_lbl.pack(fill=tk.X, padx=18)

            def worker() -> None:
                try:
                    dl_url = info["url"]
                    tmp_dir = Path(tempfile.mkdtemp(prefix="bis_update_"))
                    fname = Path(dl_url.split("?")[0]).name or "update.zip"
                    dl_path = tmp_dir / fname

                    req = urllib.request.Request(dl_url, headers={"User-Agent": f"BisEbookManager/{APP_VERSION}"})
                    with urllib.request.urlopen(req, timeout=30) as resp:
                        total_size = int(resp.headers.get("Content-Length") or 0)
                        downloaded = 0
                        with dl_path.open("wb") as out_f:
                            while True:
                                chunk = resp.read(65536)
                                if not chunk:
                                    break
                                out_f.write(chunk)
                                downloaded += len(chunk)
                                pct = (downloaded / total_size * 100.0) if total_size > 0 else 50.0
                                mb_txt = f"{downloaded / (1024 * 1024):.1f} MB"
                                if total_size > 0:
                                    mb_txt += f" / {total_size / (1024 * 1024):.1f} MB (%{int(pct)})"
                                self.after(
                                    0,
                                    lambda p=pct, m=mb_txt: (
                                        pb_var.set(p), sub_lbl.configure(text=m)
                                    ) if pwin.winfo_exists() else None,
                                )

                    expected = (info.get("sha256") or "").strip().lower()
                    if not expected:
                        raise RuntimeError("Güncelleme özeti (SHA-256) bulunamadı. Güncelleme iptal edildi.")
                    hasher = hashlib.sha256()
                    with dl_path.open("rb") as hf:
                        for chunk in iter(lambda: hf.read(1024 * 1024), b""):
                            hasher.update(chunk)
                    if hasher.hexdigest() != expected:
                        try:
                            dl_path.unlink(missing_ok=True)
                        except Exception:
                            pass
                        raise RuntimeError("İndirilen dosya doğrulanamadı (SHA-256 uyuşmuyor). Dosya silindi.")

                    if dl_path.suffix.lower() == ".zip":
                        extract_dir = tmp_dir / "extracted"
                        extract_dir.mkdir(exist_ok=True)
                        with zipfile.ZipFile(dl_path, "r") as zf:
                            zf.extractall(extract_dir)

                        # Zip içinde tek bir üst klasör varsa (örn. BisEbookManager/) onun içine gir
                        entries = [e for e in extract_dir.iterdir() if e.name != "__MACOSX"]
                        src_root = entries[0] if (len(entries) == 1 and entries[0].is_dir()) else extract_dir

                        # Kullanıcı verilerini asla ezme
                        for protected in ("library.db", "config.json", "covers"):
                            prot_p = src_root / protected
                            if prot_p.is_file():
                                prot_p.unlink(missing_ok=True)
                            elif prot_p.is_dir():
                                shutil.rmtree(prot_p, ignore_errors=True)

                        if platform.system() == "Windows" and getattr(sys, "frozen", False):
                            exe_name = Path(sys.executable).name
                            bat_path = tmp_dir / "apply_update.bat"
                            bat_content = (
                                "@echo off\r\n"
                                "timeout /t 2 /nobreak >nul\r\n"
                                f'xcopy /E /Y /I "{src_root}\\*" "{APP_DIR}\\" >nul\r\n'
                                f'start "" "{APP_DIR / exe_name}"\r\n'
                                f'rmdir /S /Q "{tmp_dir}"\r\n'
                            )
                            bat_path.write_text(bat_content, encoding="utf-8")

                            def launch_updater() -> None:
                                if pwin.winfo_exists():
                                    pwin.destroy()
                                self._show_msg(
                                    self._l("Güncelleme Başlatılıyor", "Starting Update"),
                                    self._l(
                                        "Güncelleme indirildi ve kuruluma hazır!\n\n"
                                        "Program şimdi kapanacak, güncelleme bittiğinde kendiliğinden yeniden başlayacaktır.\n\n"
                                        "Arkanıza yaslanın, her şeyi bize bırakın. Sabrınız için şimdiden teşekkür ederiz.",
                                        "The update has been downloaded and is ready to install!\n\n"
                                        "The program will now close and restart automatically once the update is complete.\n\n"
                                        "Sit back, relax, and leave everything to us. Thank you in advance for your patience!",
                                    ),
                                )
                                subprocess.Popen(["cmd", "/c", str(bat_path)], creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                                self.destroy()

                            self.after(0, launch_updater)
                            return

                        def open_extracted() -> None:
                            if pwin.winfo_exists():
                                pwin.destroy()
                            open_with_system(str(src_root))
                            self._show_msg(
                                self._l("İndirme Tamamlandı", "Download Complete"),
                                self._l(
                                    f"Güncelleme dosyaları açıldı:\n{src_root}",
                                    f"Update files extracted to:\n{src_root}",
                                ),
                            )
                        self.after(0, open_extracted)
                    else:
                        # .exe kurulum paketi ise doğrudan çalıştır
                        def run_installer() -> None:
                            if pwin.winfo_exists():
                                pwin.destroy()
                            open_with_system(str(dl_path))
                            self.destroy()
                        self.after(0, run_installer)
                except Exception as exc:
                    def on_err() -> None:
                        if pwin.winfo_exists():
                            pwin.destroy()
                        self._show_msg(
                            self._l("Güncelleme Hatası", "Update Error"),
                            self._l(
                                f"Güncelleme indirilemedi:\n{exc}",
                                f"Failed to download update:\n{exc}",
                            ),
                            kind="error",
                        )
                    self.after(0, on_err)

            threading.Thread(target=worker, daemon=True).start()

        def _apply_language(self) -> None:
            self.btn_scan.configure(text=self._t("scan_folder"))
            self.btn_folders.configure(text=self._t("watched_folders"))
            self.btn_add_file.configure(text=self._t("add_books"))
            self.btn_fulltext.configure(text=self._t("search_inside"))
            self.btn_grid.configure(text=self._t("view_grid"))
            self.btn_list.configure(text=self._t("view_list"))
            self.btn_tools.configure(text=self._t("tools_btn"))
            self.btn_lang.configure(text=self._t("lang_btn"))
            self.lbl_nav.configure(text=self._t("library"))
            self.btn_cat_mgr.configure(text=self._t("add_category"))
            self.btn_open.configure(text=self._t("open"))
            self.btn_preview.configure(text=self._t("read_inside"))
            self.btn_save_top.configure(text=self._t("save"))
            self.btn_save.configure(text=self._t("save"))
            self.btn_delete.configure(text=self._t("remove"))
            self.btn_pick_cats.configure(text=self._t("pick_cats"))
            self.fav_check.configure(text=self._t("fld_favorite"))
            self.btn_first_page.configure(text=self._t("first_page"))
            self.btn_prev_page.configure(text=self._t("prev_page"))
            self.btn_next_page.configure(text=self._t("next_page"))
            self.btn_last_page.configure(text=self._t("last_page"))

            self.search_placeholder = self._t("search_placeholder")
            if self._search_has_placeholder:
                self.search_var.set(self.search_placeholder)

            if self.selected_book is None:
                self.cover_preview.configure(text=self._t("no_book"))

            key_map = {
                "pub_type": "fld_pub_type", "title": "fld_title", "author": "fld_author", "translator": "fld_translator",
                "categories": "fld_categories", "publisher": "fld_publisher", "year": "fld_year",
                "series": "fld_series", "isbn": "fld_isbn", "tags": "fld_tags",
                "status_rating": "fld_status_rating", "notes": "fld_notes",
            }
            for k, tkey in key_map.items():
                if k in self.detail_label_map:
                    self.detail_label_map[k].configure(text=self._t(tkey))

            for col_k, tkey in (
                ("title", "col_title"), ("author", "col_author"), ("fmt", "col_fmt"),
                ("pages", "col_pages"), ("size", "col_size"), ("rating", "col_rating"),
                ("status", "col_status"), ("tags", "col_tags"),
            ):
                self.book_tree.heading(col_k, text=self._t(tkey))

            # Okuma durumu açılır listesini güncelle (veritabanında kanonik değer korunur)
            cur_canon = self._status_from_display(str(self.detail_vars["status"].get()))
            self.status_combo["values"] = [self._status_to_display(s) for s in READING_STATUSES]
            self.detail_vars["status"].set(self._status_to_display(cur_canon))

            cur_pt = self._pub_type_from_display(str(self.detail_vars["pub_type"].get()))
            self.pub_type_combo["values"] = [self._pub_type_to_display(pt) for pt in PUB_TYPES]
            self.detail_vars["pub_type"].set(self._pub_type_to_display(cur_pt))

            # Sıralama açılır listesini güncelle
            opts = SORT_OPTIONS_BY_LANG.get(self.lang, SORT_OPTIONS_BY_LANG["tr"])
            self.sort_map = {lbl: (col, desc) for lbl, col, desc in opts}
            self.sort_combo["values"] = [lbl for lbl, _, _ in opts]
            cur_sort_lbl = next(
                (lbl for lbl, col, desc in opts if col == self.sort_by and desc == self.sort_desc),
                opts[0][0],
            )
            self.sort_var.set(cur_sort_lbl)

        # ---------------- Veri Yenileme ----------------
        def refresh_all(self, reset_scroll: bool = True) -> None:
            self._refresh_sidebar()
            self.refresh_books(reset_scroll=reset_scroll)

        def _refresh_sidebar(self) -> None:
            self.nav_tree.delete(*self.nav_tree.get_children())
            facets = self.db.get_facets()

            self.nav_tree.insert("", "end", iid="all", text=f"{self._t('all_books')} ({facets['total']})")

            cat_node = self.nav_tree.insert("", "end", iid="grp_cats", text=self._t("categories"), open=True)
            cat_counts = dict(facets["categories"])
            for cname, count in facets["categories"]:
                parts = cname.split(CATEGORY_SEP)
                leaf = parts[-1]
                if len(parts) == 1:
                    parent_iid = cat_node
                    icon = "📂"
                else:
                    parent_path = CATEGORY_SEP.join(parts[:-1])
                    parent_iid = f"cat:{parent_path}"
                    if not self.nav_tree.exists(parent_iid):
                        parent_iid = cat_node
                    icon = "📁"
                self.nav_tree.insert(
                    parent_iid, "end", iid=f"cat:{cname}",
                    text=f" {icon} {leaf} ({cat_counts.get(cname, count)})",
                    open=True,
                )

            self.nav_tree.insert("", "end", iid="fav", text=f"{self._t('favorites')} ({facets['favorites']})")

            fmt_node = self.nav_tree.insert("", "end", iid="grp_fmt", text=self._t("formats"), open=True)
            for fmt, count in facets["formats"].items():
                self.nav_tree.insert(fmt_node, "end", iid=f"fmt:{fmt}", text=f"  {fmt} ({count})")

            st_node = self.nav_tree.insert("", "end", iid="grp_status", text=self._t("reading_status"), open=True)
            for st, count in facets["statuses"].items():
                self.nav_tree.insert(st_node, "end", iid=f"status:{st}", text=f"  {self._status_to_display(st)} ({count})")

            auth_node = self.nav_tree.insert("", "end", iid="grp_authors", text=self._t("authors"), open=False)
            for author, count in facets["authors"][:50]:
                self.nav_tree.insert(auth_node, "end", iid=f"author:{author}", text=f"  {author} ({count})")

            tag_node = self.nav_tree.insert("", "end", iid="grp_tags", text=self._t("tags"), open=False)
            for tag, count in facets["tags"][:50]:
                self.nav_tree.insert(tag_node, "end", iid=f"tag:{tag}", text=f"  #{tag} ({count})")

        def _reset_view_scroll(self) -> None:
            try:
                self.grid_canvas.yview_moveto(0.0)
                self.book_tree.yview_moveto(0.0)
            except Exception:
                pass

        def refresh_books(self, reset_scroll: bool = True) -> None:
            self.books = self.db.list_books(
                search=self._get_search_query(),
                fmt=self.filter_fmt,
                status=self.filter_status,
                author=self.filter_author,
                category=self.filter_category,
                tag=self.filter_tag,
                favorite_only=self.filter_fav,
                sort_by=self.sort_by,
                descending=self.sort_desc,
            )
            if reset_scroll:
                self.grid_page = 0
            self._render_current_view()
            if reset_scroll:
                self._reset_view_scroll()
            self.status_lbl.configure(
                text=f"{self._t('showing')}: {len(self.books)} {self._t('books_word')}  |  {self._t('db_word')}: {self.db.db_path}"
            )

        def set_view_mode(self, mode: str) -> None:
            self.view_mode = mode
            self.grid_frame.pack_forget()
            self.list_frame.pack_forget()
            if mode == "grid":
                self.grid_frame.pack(fill=tk.BOTH, expand=True)
            else:
                self.list_frame.pack(fill=tk.BOTH, expand=True)
            self._render_current_view()

        def _render_current_view(self) -> None:
            if self.view_mode == "grid":
                self._render_grid()
            else:
                self._render_list()

        # ---------------- Kapak Rafı (Grid) ----------------
        def _make_cover_thumbnail(self, book: Book, size: Tuple[int, int]) -> Any:
            cache_key = f"{book.file_hash}_{Path(book.cover_path).name if book.cover_path else ''}_{size[0]}x{size[1]}_{self.theme_name}"
            if cache_key in self.photo_cache:
                return self.photo_cache[cache_key]
            if not (HAS_PIL and HAS_IMAGETK):
                return None

            img = None
            resolved_cover: Optional[Path] = None
            if book.cover_path and Path(book.cover_path).exists():
                resolved_cover = Path(book.cover_path)
            else:
                # Taşınan veritabanları için aktif .db yanındaki covers klasöründe ara
                local_covers = covers_dir_for_db(self.db.db_path)
                candidates = []
                if book.cover_path:
                    candidates.append(local_covers / Path(book.cover_path).name)
                if book.file_hash:
                    candidates.append(local_covers / f"{book.file_hash}.jpg")
                for cand in candidates:
                    if cand.exists():
                        resolved_cover = cand
                        break

            if resolved_cover is not None:
                try:
                    img = Image.open(resolved_cover).convert("RGB")
                    img.thumbnail(size)
                except Exception:
                    img = None

            if img is None:
                # Şık varsayılan kapak çizimi
                bg_color = "#7F1D1D" if book.fmt == "PDF" else "#065F46"
                img = Image.new("RGB", size, bg_color)
                draw = ImageDraw.Draw(img)
                draw.rectangle([8, 8, size[0] - 8, size[1] - 8], outline="#FFFFFF", width=2)
                draw.text((16, 18), book.fmt, fill="#FDE68A")
                title_lines = [book.title[i : i + 16] for i in range(0, min(len(book.title), 64), 16)]
                y = 54
                for line in title_lines:
                    draw.text((16, y), line, fill="#FFFFFF")
                    y += 18
                draw.text((16, size[1] - 32), book.author[:18], fill="#E2E8F0")

            photo = ImageTk.PhotoImage(img)
            self.photo_cache[cache_key] = photo
            return photo

        def _style_card(self, book_id: Optional[int], selected: bool) -> None:
            if book_id is None or book_id not in self._card_widgets:
                return
            c = self.c
            rect_id = self._card_widgets[book_id]
            try:
                self.grid_canvas.itemconfigure(
                    rect_id,
                    fill=c["card_sel"] if selected else c["card"],
                    outline=c["accent"] if selected else c["border"],
                    width=2 if selected else 1,
                )
            except Exception:
                pass

        def _render_grid(self) -> None:
            self._card_widgets.clear()
            cv = self.grid_canvas
            cv.delete("all")

            c = self.c
            if not self.books:
                self._render_pager_buttons(0, 0)
                cw = max(cv.winfo_width(), 520)
                cv.create_text(
                    cw // 2, 120,
                    text=self._t("empty_shelf"),
                    fill=c["muted"], font=("Segoe UI", 11), justify=tk.CENTER
                )
                cv.configure(scrollregion=(0, 0, cw, 260))
                return

            canvas_w = cv.winfo_width()
            if canvas_w < 100:
                canvas_w = 680
            card_w, card_h = 168, 265
            gap = 16
            pad = 14
            cols = max(3, (canvas_w - pad) // (card_w + gap))
            self._last_grid_cols = cols

            total_books = len(self.books)
            total_pages = max(1, (total_books + self.grid_page_size - 1) // self.grid_page_size)
            if self.grid_page >= total_pages:
                self.grid_page = total_pages - 1
            if self.grid_page < 0:
                self.grid_page = 0

            p_start = self.grid_page * self.grid_page_size
            p_end = min(p_start + self.grid_page_size, total_books)
            page_books = self.books[p_start:p_end]

            self._render_pager_buttons(total_books, total_pages)

            max_y = pad
            for idx, book in enumerate(page_books):
                r, col = divmod(idx, cols)
                x0 = pad + col * (card_w + gap)
                y0 = pad + r * (card_h + gap)
                x1 = x0 + card_w
                y1 = y0 + card_h
                max_y = max(max_y, y1 + pad)

                is_sel = (book.id in self.selected_ids) or (self.selected_book is not None and self.selected_book.id == book.id)
                tag = f"card_{book.id}"

                rect_id = cv.create_rectangle(
                    x0, y0, x1, y1,
                    fill=c["card_sel"] if is_sel else c["card"],
                    outline=c["accent"] if is_sel else c["border"],
                    width=2 if is_sel else 1,
                    tags=(tag,),
                )
                if book.id is not None:
                    self._card_widgets[book.id] = rect_id  # type: ignore[assignment]

                thumb = self._make_cover_thumbnail(book, (124, 168))
                if thumb:
                    cv.create_image(x0 + card_w // 2, y0 + 94, image=thumb, tags=(tag,))
                else:
                    badge_col = c["pdf_badge"] if book.fmt == "PDF" else c["epub_badge"]
                    cv.create_rectangle(
                        x0 + 22, y0 + 12, x1 - 22, y0 + 176,
                        fill=badge_col, outline="", tags=(tag,),
                    )
                    cv.create_text(
                        x0 + card_w // 2, y0 + 94,
                        text=book.fmt, fill="#FFFFFF", font=("Segoe UI", 12, "bold"), tags=(tag,),
                    )

                title_short = book.title if len(book.title) <= 22 else book.title[:20] + "…"
                cv.create_text(
                    x0 + 10, y0 + 190, text=title_short, fill=c["fg"],
                    font=("Segoe UI", 9, "bold"), anchor="nw", width=card_w - 20, tags=(tag,),
                )

                author_short = book.author if len(book.author) <= 22 else book.author[:20] + "…"
                cv.create_text(
                    x0 + 10, y0 + 214, text=author_short, fill=c["muted"],
                    font=("Segoe UI", 8), anchor="nw", width=card_w - 20, tags=(tag,),
                )

                badge_bg = c["pdf_badge"] if book.fmt == "PDF" else c["epub_badge"]
                cv.create_rectangle(
                    x0 + 10, y1 - 26, x0 + 48, y1 - 9,
                    fill=badge_bg, outline="", tags=(tag,),
                )
                cv.create_text(
                    x0 + 29, y1 - 17, text=book.fmt, fill="#FFFFFF",
                    font=("Segoe UI", 7, "bold"), tags=(tag,),
                )

                type_icon = PUB_TYPE_ICONS.get(book.pub_type or "Kitap", "📘")
                cv.create_text(
                    x1 - 10, y1 - 18, text=type_icon, fill=c["fg"],
                    font=("Segoe UI Emoji", 13), anchor="e", tags=(tag,),
                )

                if book.rating:
                    stars = "★" * book.rating + "☆" * (5 - book.rating)
                    cv.create_text(
                        x1 - 36, y1 - 17, text=stars, fill=c["star"],
                        font=("Segoe UI", 8), anchor="e", tags=(tag,),
                    )

                cv.tag_bind(tag, "<Button-1>", lambda e, b=book: self._on_card_click(e, b))
                cv.tag_bind(tag, "<Double-1>", lambda e, b=book: (self.select_book(b), self.on_open_book()))
                cv.tag_bind(tag, "<Button-3>", lambda e, b=book: self._on_card_right_click(e, b))

            total_w = pad + cols * (card_w + gap)
            cv.configure(scrollregion=(0, 0, total_w, max_y))

        def _render_list(self) -> None:
            self.book_tree.delete(*self.book_tree.get_children())
            for b in self.books:
                stars = "★" * b.rating if b.rating else "-"
                self.book_tree.insert(
                    "", "end", iid=str(b.id),
                    values=(
                        b.title, b.author, b.fmt, b.pages or "-",
                        format_size(b.file_size), stars, self._status_to_display(b.status), b.tags,
                    ),
                )

        # ---------------- Olay İşleyiciler ----------------
        def _get_search_query(self) -> str:
            if self._search_has_placeholder:
                return ""
            return self.search_var.get().strip()

        def _on_search_change(self, *_args: Any) -> None:
            if self._search_has_placeholder:
                return
            if self._search_after_id is not None:
                try:
                    self.after_cancel(self._search_after_id)
                except Exception:
                    pass
            self._search_after_id = self.after(180, self.refresh_books)

        def _on_search_focus_in(self, _event: Any = None) -> None:
            self.search_box.configure(highlightbackground=self.c["accent"])
            if self._search_has_placeholder:
                self._search_has_placeholder = False
                self.search_var.set("")
                self.search_entry.configure(fg=self.c["fg"])

        def _on_search_focus_out(self, _event: Any = None) -> None:
            self.search_box.configure(highlightbackground=self.c["border"])
            if not self.search_var.get().strip():
                self._search_has_placeholder = True
                self.search_var.set(self.search_placeholder)
                self.search_entry.configure(fg=self.c["muted"])

        def _clear_search(self) -> None:
            self._search_has_placeholder = False
            self.search_var.set("")
            self.search_entry.configure(fg=self.c["fg"])
            self.search_entry.focus_set()
            self.refresh_books()

        def _render_pager_buttons(self, total_books: int, total_pages: int) -> None:
            c = self.c
            for w in self.page_btns_frame.winfo_children():
                w.destroy()

            has_prev = total_pages > 1 and self.grid_page > 0
            has_next = total_pages > 1 and (self.grid_page + 1) < total_pages
            self.btn_first_page.configure(state=tk.NORMAL if has_prev else tk.DISABLED)
            self.btn_prev_page.configure(state=tk.NORMAL if has_prev else tk.DISABLED)
            self.btn_next_page.configure(state=tk.NORMAL if has_next else tk.DISABLED)
            self.btn_last_page.configure(state=tk.NORMAL if has_next else tk.DISABLED)

            if total_books == 0 or total_pages == 0:
                tk.Label(
                    self.page_btns_frame, text="0 kitap", bg=c["panel"], fg=c["muted"],
                    font=("Segoe UI", 8, "bold")
                ).pack(side=tk.LEFT, padx=4)
                return

            # Gösterilecek sayfa indekslerini hesapla: ilk grup, aktif pencere, son grup
            if total_pages <= 7:
                indices: List[Optional[int]] = list(range(total_pages))
            else:
                cur = self.grid_page
                pages_set = {0, total_pages - 1, cur}
                if cur - 1 >= 0:
                    pages_set.add(cur - 1)
                if cur + 1 < total_pages:
                    pages_set.add(cur + 1)
                if cur == 0:
                    pages_set.add(1)
                    pages_set.add(2)
                elif cur == total_pages - 1:
                    pages_set.add(total_pages - 2)
                    pages_set.add(total_pages - 3)
                ordered = sorted(pages_set)
                indices = []
                for idx_i, p_num in enumerate(ordered):
                    if idx_i > 0 and p_num > ordered[idx_i - 1] + 1:
                        indices.append(None)  # "..."
                    indices.append(p_num)

            for p_num in indices:
                if p_num is None:
                    tk.Label(
                        self.page_btns_frame, text="…", bg=c["panel"], fg=c["muted"],
                        font=("Segoe UI", 9, "bold"), padx=3
                    ).pack(side=tk.LEFT)
                    continue
                s_idx = p_num * self.grid_page_size + 1
                e_idx = min((p_num + 1) * self.grid_page_size, total_books)
                is_cur = p_num == self.grid_page
                tk.Button(
                    self.page_btns_frame,
                    text=f"({s_idx}-{e_idx})",
                    command=lambda target=p_num: self._goto_grid_page(target),
                    bg=c["accent"] if is_cur else c["card"],
                    fg=c["accent_fg"] if is_cur else c["fg"],
                    activebackground=c["accent"],
                    activeforeground=c["accent_fg"],
                    relief=tk.FLAT, padx=6, pady=2, cursor="hand2",
                    font=("Segoe UI", 8, "bold" if is_cur else "normal"),
                ).pack(side=tk.LEFT, padx=2)

        def _goto_grid_page(self, page_index: int) -> None:
            total_pages = max(1, (len(self.books) + self.grid_page_size - 1) // self.grid_page_size)
            target = max(0, min(page_index, total_pages - 1))
            if target != self.grid_page:
                self.grid_page = target
                self._render_grid()
                self._reset_view_scroll()

        def _first_grid_page(self) -> None:
            self._goto_grid_page(0)

        def _last_grid_page(self) -> None:
            total_pages = max(1, (len(self.books) + self.grid_page_size - 1) // self.grid_page_size)
            self._goto_grid_page(total_pages - 1)

        def _prev_grid_page(self) -> None:
            self._goto_grid_page(self.grid_page - 1)

        def _next_grid_page(self) -> None:
            self._goto_grid_page(self.grid_page + 1)

        def _on_canvas_bg_click(self, _event: Any) -> None:
            # Kart üzerine değil rafın boş arka planına tıklandıysa seçimi ve sağ paneli temizle
            if self.grid_canvas.find_withtag("current"):
                return
            if self.selected_ids or self.selected_book is not None:
                for sid in list(self.selected_ids):
                    self._style_card(sid, False)
                if self.selected_book and self.selected_book.id is not None:
                    self._style_card(self.selected_book.id, False)
                self.selected_ids.clear()
                self._last_clicked_id = None
                self._clear_book_details()
                self.status_lbl.configure(
                    text=f"{self._t('showing')}: {len(self.books)} {self._t('books_word')}  |  {self._t('db_word')}: {self.db.db_path}"
                )

        def _on_grid_resize(self, event: Any) -> None:
            if abs(event.width - self._last_canvas_w) < 6:
                return
            self._last_canvas_w = event.width
            if self.view_mode == "grid" and self.books and event.width > 100:
                new_cols = max(3, event.width // (168 + 16))
                if new_cols != self._last_grid_cols:
                    if self._resize_after_id is not None:
                        try:
                            self.after_cancel(self._resize_after_id)
                        except Exception:
                            pass
                    self._resize_after_id = self.after(120, self._render_grid)

        def _is_descendant(self, widget: Any, ancestor: Any) -> bool:
            w = widget
            while w is not None:
                if w == ancestor:
                    return True
                w = getattr(w, "master", None)
            return False

        def _on_mousewheel(self, event: Any) -> None:
            try:
                target = self.winfo_containing(event.x_root, event.y_root)
            except Exception:
                target = event.widget
            if target is None:
                return
            delta = int(-1 * (event.delta / 120))
            if delta == 0:
                delta = -1 if event.delta > 0 else 1
            if self.view_mode == "grid" and self._is_descendant(target, self.grid_frame):
                self.grid_canvas.yview_scroll(delta, "units")
            elif self._is_descendant(target, self.right_panel):
                if not isinstance(target, tk.Text):
                    self.detail_canvas.yview_scroll(delta, "units")

        def _on_sort_change(self, _event: Any) -> None:
            self.sort_by, self.sort_desc = self.sort_map[self.sort_var.get()]
            self.refresh_books()

        def _on_nav_select(self, _event: Any) -> None:
            sel = self.nav_tree.selection()
            if not sel:
                return
            key = sel[0]
            self.filter_fmt = self.filter_status = self.filter_author = self.filter_category = self.filter_tag = None
            self.filter_fav = False

            if key == "fav":
                self.filter_fav = True
            elif key.startswith("fmt:"):
                self.filter_fmt = key.split(":", 1)[1]
            elif key.startswith("status:"):
                self.filter_status = key.split(":", 1)[1]
            elif key.startswith("cat:"):
                self.filter_category = key.split(":", 1)[1]
            elif key.startswith("author:"):
                self.filter_author = key.split(":", 1)[1]
            elif key.startswith("tag:"):
                self.filter_tag = key.split(":", 1)[1]
            elif key.startswith("grp_"):
                return
            self.refresh_books()

        def _on_list_select(self, _event: Any) -> None:
            sel = self.book_tree.selection()
            self.selected_ids = {int(i) for i in sel}
            if not sel:
                return
            book = self.db.get_book(int(sel[-1]))
            if book:
                self._show_book_details(book)
            if len(self.selected_ids) > 1:
                self.status_lbl.configure(
                    text=f"{len(self.selected_ids)} kitap seçili  |  Sağ tıklayıp 'Seçilileri Kaldır' diyebilirsiniz."
                )

        def _on_card_click(self, event: Any, book: Book) -> None:
            if book.id is None:
                return
            ctrl = bool(event.state & 0x0004)
            shift = bool(event.state & 0x0001)

            if shift and self._last_clicked_id is not None:
                ids_in_order = [b.id for b in self.books if b.id is not None]
                if self._last_clicked_id in ids_in_order and book.id in ids_in_order:
                    i1 = ids_in_order.index(self._last_clicked_id)
                    i2 = ids_in_order.index(book.id)
                    lo, hi = min(i1, i2), max(i1, i2)
                    range_ids = set(ids_in_order[lo : hi + 1])
                    if not ctrl:
                        for old_id in list(self.selected_ids - range_ids):
                            self._style_card(old_id, False)
                        self.selected_ids = range_ids
                    else:
                        self.selected_ids |= range_ids
                    for sid in self.selected_ids:
                        self._style_card(sid, True)
                    self._show_book_details(book)
                    self.status_lbl.configure(
                        text=f"{len(self.selected_ids)} kitap seçili  |  Sağ tıklayıp kaldırabilirsiniz."
                    )
                    return

            if ctrl:
                if book.id in self.selected_ids:
                    self.selected_ids.remove(book.id)
                    self._style_card(book.id, False)
                else:
                    self.selected_ids.add(book.id)
                    self._style_card(book.id, True)
                    self._show_book_details(book)
                self._last_clicked_id = book.id
                if self.selected_ids:
                    self.status_lbl.configure(
                        text=f"{len(self.selected_ids)} kitap seçili  |  Sağ tıklayıp kaldırabilirsiniz."
                    )
                else:
                    self.status_lbl.configure(
                        text=f"{self._t('showing')}: {len(self.books)} {self._t('books_word')}  |  {self._t('db_word')}: {self.db.db_path}"
                    )
                return

            # Normal tekil tıklama
            self.select_book(book)

        def _on_card_right_click(self, event: Any, book: Book) -> None:
            if book.id is not None and book.id not in self.selected_ids:
                self.select_book(book)
            self._show_book_context_menu(event)

        def _on_list_right_click(self, event: Any) -> None:
            row_id = self.book_tree.identify_row(event.y)
            if not row_id:
                return
            if row_id not in self.book_tree.selection():
                self.book_tree.selection_set(row_id)
                self.selected_ids = {int(row_id)}
                book = self.db.get_book(int(row_id))
                if book:
                    self._show_book_details(book)
            self._show_book_context_menu(event)

        def _show_book_context_menu(self, event: Any) -> None:
            c = self.c
            count = len(self.selected_ids)
            if count == 0 and self.selected_book and self.selected_book.id is not None:
                self.selected_ids = {self.selected_book.id}
                count = 1
            if count == 0:
                return

            menu = tk.Menu(
                self, tearoff=0, bg=c["panel"], fg=c["fg"],
                activebackground=c["accent"], activeforeground=c["accent_fg"],
                font=("Segoe UI", 9)
            )
            if count == 1:
                menu.add_command(label=self._t("ctx_open"), command=self.on_open_book)
                menu.add_command(label=self._t("ctx_reader"), command=self.on_builtin_reader)
                menu.add_command(label=self._t("ctx_folder"), command=self.on_open_folder)
                menu.add_command(label=self._t("ctx_cover"), command=self.on_change_cover)
                menu.add_separator()
            # Kategoriye Ekle alt menüsü (tekli veya çoklu seçimde çalışır)
            cat_menu = tk.Menu(
                menu, tearoff=0, bg=c["panel"], fg=c["fg"],
                activebackground=c["accent"], activeforeground=c["accent_fg"],
                font=("Segoe UI", 9)
            )
            all_cats = self.db.list_categories()
            if all_cats:
                for cname in all_cats:
                    depth = cname.count(CATEGORY_SEP)
                    leaf = cname.split(CATEGORY_SEP)[-1]
                    prefix = ("   " * depth) + ("📁 " if depth else "📂 ")
                    cat_menu.add_command(
                        label=f"{prefix}{leaf}",
                        command=lambda cat=cname: self._assign_category_to_selected(cat),
                    )
                cat_menu.add_separator()
            cat_menu.add_command(label=self._t("ctx_manage_cats"), command=self.on_manage_categories)
            cat_title = self._t("ctx_add_cat_n", n=count) if count > 1 else self._t("ctx_add_cat_1")
            menu.add_cascade(label=cat_title, menu=cat_menu)

            # Kategoriden Çıkar alt menüsü (seçili kitapların sahip olduğu kategoriler)
            sel_ids_now = list(self.selected_ids)
            assigned_cats = set()
            for bid in sel_ids_now:
                bk = self.db.get_book(bid)
                if bk:
                    for bc in bk.category_list():
                        assigned_cats.add(bc)
            if assigned_cats:
                rem_menu = tk.Menu(
                    menu, tearoff=0, bg=c["panel"], fg=c["fg"],
                    activebackground=c["accent"], activeforeground=c["accent_fg"],
                    font=("Segoe UI", 9)
                )
                for cname in sorted(assigned_cats, key=lambda s: [normalize_tr(p) for p in s.split(CATEGORY_SEP)]):
                    rem_menu.add_command(
                        label=f"✖ {cname}",
                        command=lambda cat=cname: self._remove_category_from_selected(cat),
                    )
                rem_menu.add_separator()
                rem_menu.add_command(
                    label=self._t("ctx_clear_cats"),
                    command=self._clear_categories_from_selected,
                )
                rem_title = self._t("ctx_rem_cat_n", n=count) if count > 1 else self._t("ctx_rem_cat_1")
                menu.add_cascade(label=rem_title, menu=rem_menu)

            # Yayın Türünü Değiştir alt menüsü (tekli ve çoklu seçimde çalışır)
            pt_menu = tk.Menu(
                menu, tearoff=0, bg=c["panel"], fg=c["fg"],
                activebackground=c["accent"], activeforeground=c["accent_fg"],
                font=("Segoe UI", 9)
            )
            for pt_canon in PUB_TYPES:
                ic = PUB_TYPE_ICONS.get(pt_canon, "📘")
                disp = self._pub_type_to_display(pt_canon)
                pt_menu.add_command(
                    label=f"{ic}  {disp}",
                    command=lambda pt=pt_canon: self._set_pub_type_for_selected(pt),
                )
            pt_title = self._t("ctx_pub_type_n", n=count) if count > 1 else self._t("ctx_pub_type_1")
            menu.add_cascade(label=pt_title, menu=pt_menu)

            ft_label = self._t("ctx_ft_n", n=count) if count > 1 else self._t("ctx_ft_1")
            menu.add_command(label=ft_label, command=self._on_fulltext_selected_books)
            menu.add_separator()
            menu.add_command(label=self._t("ctx_sel_all"), command=self._select_all_visible)
            menu.add_separator()
            del_label = self._t("ctx_del_n", n=count) if count > 1 else self._t("ctx_del_1")
            menu.add_command(label=del_label, command=self.on_delete_book)
            try:
                menu.tk_popup(event.x_root, event.y_root)
            finally:
                menu.grab_release()

        def _assign_category_to_selected(self, category: str) -> None:
            ids = list(self.selected_ids)
            if not ids and self.selected_book and self.selected_book.id is not None:
                ids = [self.selected_book.id]
            if not ids:
                return
            updated = self.db.add_category_to_books(ids, category)
            if self.selected_book and self.selected_book.id is not None:
                fresh = self.db.get_book(self.selected_book.id)
                if fresh:
                    self._show_book_details(fresh)
            self.refresh_all(reset_scroll=False)
            self.status_lbl.configure(
                text=f"{updated} kitap '{category}' kategorisine eklendi."
            )

        def _remove_category_from_selected(self, category: str) -> None:
            ids = list(self.selected_ids)
            if not ids and self.selected_book and self.selected_book.id is not None:
                ids = [self.selected_book.id]
            if not ids:
                return
            updated = self.db.remove_category_from_books(ids, category)
            if self.selected_book and self.selected_book.id is not None:
                fresh = self.db.get_book(self.selected_book.id)
                if fresh:
                    self._show_book_details(fresh)
            self.refresh_all(reset_scroll=False)
            self.status_lbl.configure(
                text=f"{updated} kitap '{category}' kategorisinden çıkarıldı."
            )

        def _clear_categories_from_selected(self) -> None:
            ids = list(self.selected_ids)
            if not ids and self.selected_book and self.selected_book.id is not None:
                ids = [self.selected_book.id]
            if not ids:
                return
            updated = self.db.clear_categories_from_books(ids)
            if self.selected_book and self.selected_book.id is not None:
                fresh = self.db.get_book(self.selected_book.id)
                if fresh:
                    self._show_book_details(fresh)
            self.refresh_all(reset_scroll=False)
            self.status_lbl.configure(text=f"{updated} kitabın kategorileri temizlendi.")

        def on_change_cover(self) -> None:
            if not self.selected_book or self.selected_book.id is None:
                return
            img_path = filedialog.askopenfilename(
                title="Yeni Kapak Görseli Seçin",
                filetypes=[
                    ("Görsel Dosyaları", "*.jpg *.jpeg *.png *.webp *.bmp"),
                    ("Tüm Dosyalar", "*.*"),
                ],
            )
            if not img_path:
                return
            new_cover = self.db.set_book_cover(self.selected_book.id, Path(img_path))
            if not new_cover:
                self._show_msg("Hata", "Kapak görseli yüklenemedi.")
                return
            fresh = self.db.get_book(self.selected_book.id)
            if fresh:
                self._show_book_details(fresh)
            self.refresh_books(reset_scroll=False)
            self.status_lbl.configure(text=f"Kapak güncellendi: {self.selected_book.title}")

        def _set_pub_type_for_selected(self, pub_type: str) -> None:
            ids = list(self.selected_ids)
            if not ids and self.selected_book and self.selected_book.id is not None:
                ids = [self.selected_book.id]
            if not ids:
                return
            updated = self.db.set_pub_type_for_books(ids, pub_type)
            if self.selected_book and self.selected_book.id is not None:
                fresh = self.db.get_book(self.selected_book.id)
                if fresh:
                    self._show_book_details(fresh)
            self.refresh_books(reset_scroll=False)
            disp = self._pub_type_to_display(pub_type)
            msg = self._l(
                f"{updated} eser '{disp}' olarak güncellendi.",
                f"Updated {updated} item(s) to '{disp}'.",
            )
            self.status_lbl.configure(text=msg)
            self._show_toast(f"✔  {msg}")

        def _on_fulltext_selected_books(self) -> None:
            ids = list(self.selected_ids)
            if not ids and self.selected_book and self.selected_book.id is not None:
                ids = [self.selected_book.id]
            chosen = [b for b in (self.db.get_book(i) for i in ids) if b is not None]
            if not chosen:
                return
            self.on_fulltext_search(target_books_override=chosen)

        def _select_all_visible(self) -> None:
            if self.view_mode == "grid":
                p_start = self.grid_page * self.grid_page_size
                p_end = min(p_start + self.grid_page_size, len(self.books))
                page_ids = {b.id for b in self.books[p_start:p_end] if b.id is not None}
                self.selected_ids = page_ids
                for sid in page_ids:
                    self._style_card(sid, True)
            else:
                all_iids = self.book_tree.get_children()
                self.book_tree.selection_set(all_iids)
                self.selected_ids = {int(i) for i in all_iids}
            if self.selected_ids:
                self.status_lbl.configure(
                    text=f"{len(self.selected_ids)} kitap seçili  |  Sağ tıklayıp veya Delete ile kaldırabilirsiniz."
                )

        def _is_typing_focus(self) -> bool:
            w = self.focus_get()
            return isinstance(w, (tk.Entry, tk.Text, ttk.Entry, ttk.Combobox))

        def _on_delete_key(self, _event: Any = None) -> None:
            if self._is_typing_focus():
                return
            if self.selected_ids or self.selected_book:
                self.on_delete_book()

        def _on_select_all_key(self, _event: Any = None) -> Any:
            if self._is_typing_focus():
                return None
            self._select_all_visible()
            return "break"

        def _clear_book_details(self) -> None:
            self.selected_book = None
            self.cover_preview.configure(image="", text=self._t("no_book"))
            self.cover_preview.image = None  # type: ignore[attr-defined]
            for key in ("title", "author", "translator", "publisher", "year", "series", "category", "isbn", "tags"):
                self.detail_vars[key].set("")
            self.detail_vars["pub_type"].set(self._pub_type_to_display("Kitap"))
            self.detail_vars["status"].set(self._status_to_display("Okunacak"))
            self.detail_vars["rating"].set(0)
            self.detail_vars["favorite"].set(0)
            self.notes_text.delete("1.0", tk.END)
            self.file_info_lbl.configure(text="")

        def _show_book_details(self, book: Book) -> None:
            self.selected_book = book
            thumb = self._make_cover_thumbnail(book, (150, 205))
            if thumb:
                self.cover_preview.configure(image=thumb, text="")
                self.cover_preview.image = thumb  # type: ignore[attr-defined]
            else:
                self.cover_preview.configure(image="", text=f"{book.fmt}\n{book.title[:24]}")

            self.detail_vars["pub_type"].set(self._pub_type_to_display(book.pub_type or "Kitap"))
            self.detail_vars["title"].set(book.title)
            self.detail_vars["author"].set(book.author)
            self.detail_vars["translator"].set(book.translator)
            self.detail_vars["publisher"].set(book.publisher)
            self.detail_vars["year"].set(book.year)
            self.detail_vars["series"].set(book.series)
            self.detail_vars["category"].set(book.category)
            self.detail_vars["isbn"].set(book.isbn)
            self.detail_vars["tags"].set(book.tags)
            self.detail_vars["status"].set(self._status_to_display(book.status))
            self.detail_vars["rating"].set(book.rating)
            self.detail_vars["favorite"].set(book.favorite)

            self.notes_text.delete("1.0", tk.END)
            self.notes_text.insert("1.0", book.notes or book.description or "")

            self.file_info_lbl.configure(
                text=self._l(f"Format: {book.fmt} | Sayfa/Bölüm: {book.pages} | Boyut: {format_size(book.file_size)}\nYol: {book.file_path}", f"Format: {book.fmt} | Pages/Ch: {book.pages} | Size: {format_size(book.file_size)}\nPath: {book.file_path}")
            )

        def select_book(self, book: Book, rerender_grid: bool = True) -> None:
            old_ids = set(self.selected_ids)
            if self.selected_book and self.selected_book.id is not None:
                old_ids.add(self.selected_book.id)
            self.selected_ids = {book.id} if book.id is not None else set()
            self._last_clicked_id = book.id
            self._show_book_details(book)
            if rerender_grid and self.view_mode == "grid":
                for oid in old_ids:
                    if oid != book.id:
                        self._style_card(oid, False)
                self._style_card(book.id, True)

        # ---------------- İşlemler ----------------
        def _run_scan_with_progress(
            self,
            folders: List[Path],
            parent_win: Optional[tk.Misc] = None,
            on_done: Optional[Callable[[], None]] = None,
            title: str = "Klasörler Taranıyor",
        ) -> None:
            c = self.c
            owner = parent_win if parent_win is not None else self
            prog_win = tk.Toplevel(owner)
            prog_win.title(title)
            prog_win.geometry("500x195")
            prog_win.resizable(False, False)
            prog_win.configure(bg=c["panel"])
            prog_win.transient(owner)
            prog_win.grab_set()

            # Ortala
            prog_win.update_idletasks()
            x = (prog_win.winfo_screenwidth() - 500) // 2
            y = (prog_win.winfo_screenheight() - 195) // 2
            prog_win.geometry(f"500x195+{x}+{y}")

            cancel_event = threading.Event()

            lbl_head = tk.Label(
                prog_win, text=self._l("Dosyalar hazırlanıyor...", "Preparing files..."), bg=c["panel"], fg=c["fg"],
                font=("Segoe UI", 10, "bold"), anchor="w"
            )
            lbl_head.pack(fill=tk.X, padx=18, pady=(16, 4))

            lbl_counts = tk.Label(
                prog_win, text=self._l("İşlenen: 0 / 0   |   Kalan: 0   |   %0", "Processed: 0 / 0   |   Remaining: 0   |   0%"),
                bg=c["panel"], fg="#60A5FA", font=("Segoe UI", 9, "bold"), anchor="w"
            )
            lbl_counts.pack(fill=tk.X, padx=18, pady=(0, 8))

            pb_var = tk.DoubleVar(value=0.0)
            pb = ttk.Progressbar(
                prog_win, orient=tk.HORIZONTAL, mode="determinate",
                maximum=100.0, variable=pb_var, style="BisSplash.Horizontal.TProgressbar"
            )
            pb.pack(fill=tk.X, padx=18, pady=(0, 8))

            lbl_file = tk.Label(
                prog_win, text="", bg=c["panel"], fg=c["muted"],
                font=("Segoe UI", 8), anchor="w"
            )
            lbl_file.pack(fill=tk.X, padx=18, pady=(0, 10))

            def do_cancel() -> None:
                cancel_event.set()
                lbl_head.configure(text=self._l("İptal ediliyor, lütfen bekleyin...", "Cancelling, please wait..."))
                btn_cancel.configure(state=tk.DISABLED)

            btn_cancel = tk.Button(
                prog_win, text=self._l("✖ İptal Et", "✖ Cancel"), command=do_cancel,
                bg=c["card"], fg=c["fg"], relief=tk.FLAT, padx=14, pady=4,
                cursor="hand2", font=("Segoe UI", 9)
            )
            btn_cancel.pack(side=tk.RIGHT, padx=18, pady=(0, 12))
            prog_win.protocol("WM_DELETE_WINDOW", do_cancel)

            def worker() -> None:
                # Önce tüm geçerli klasörlerdeki PDF/EPUB dosyalarını topla ki toplam ve kalan kesin bilinsin
                all_files: List[Tuple[Path, Path]] = []
                missing_folders = 0
                valid_folders: List[Path] = []
                for fld in folders:
                    if not fld.exists():
                        missing_folders += 1
                        continue
                    valid_folders.append(fld)
                    for root, _, filenames in os.walk(fld):
                        for name in filenames:
                            fp = Path(root) / name
                            if fp.suffix.lower() in SUPPORTED_EXTS:
                                all_files.append((fld, fp))

                total = len(all_files)
                added = 0
                skipped = 0
                errors = 0
                processed = 0

                def update_ui(done: int, fname: str, fld_name: str) -> None:
                    if not prog_win.winfo_exists():
                        return
                    rem = max(0, total - done)
                    pct = int((done / total) * 100) if total > 0 else 100
                    lbl_head.configure(text=self._l(f"Taranıyor: {fld_name}", f"Scanning: {fld_name}"))
                    lbl_counts.configure(
                        text=self._l(
                            f"İşlenen: {done} / {total}   |   Kalan: {rem}   |   %{pct}",
                            f"Processed: {done} / {total}   |   Remaining: {rem}   |   {pct}%",
                        )
                    )
                    pb_var.set(pct)
                    short_name = fname if len(fname) <= 58 else fname[:55] + "…"
                    lbl_file.configure(text=self._l(f"Dosya: {short_name}", f"File: {short_name}"))
                    self.status_lbl.configure(
                        text=self._l(f"Taranıyor ({done}/{total}, kalan {rem}): {short_name}", f"Scanning ({done}/{total}, remaining {rem}): {short_name}")
                    )

                self.after(0, lambda: update_ui(0, "Tarama başlıyor...", valid_folders[0].name if valid_folders else "-"))

                for idx, (fld, fpath) in enumerate(all_files, start=1):
                    if cancel_event.is_set():
                        break
                    self.after(0, lambda i=idx, fn=fpath.name, fl=fld.name: update_ui(i, fn, fl))
                    try:
                        book = self.extractor.extract(fpath)
                        _, is_new = self.db.upsert_book(book)
                        if is_new:
                            added += 1
                        else:
                            skipped += 1
                    except Exception:
                        errors += 1
                    processed = idx

                if not cancel_event.is_set():
                    for fld in valid_folders:
                        self.db.mark_folder_scanned(fld)

                summary = {
                    "total": total,
                    "processed": processed,
                    "added": added,
                    "skipped": skipped,
                    "errors": errors,
                    "missing": missing_folders,
                    "cancelled": cancel_event.is_set(),
                }

                def finish() -> None:
                    try:
                        if prog_win.winfo_exists():
                            prog_win.destroy()
                    except Exception:
                        pass
                    if on_done:
                        on_done()
                    self.refresh_all()
                    header = self._l("Tarama İptal Edildi", "Scan Cancelled") if summary["cancelled"] else self._l("Tarama Tamamlandı", "Scan Complete")
                    msg = self._l(
                        f"Toplam bulunan dosya: {summary['total']}\n"
                        f"İşlenen: {summary['processed']}\n"
                        f"Yeni eklenen: {summary['added']}\n"
                        f"Zaten kayıtlı: {summary['skipped']}\n"
                        f"Hata: {summary['errors']}",
                        f"Total files found: {summary['total']}\n"
                        f"Processed: {summary['processed']}\n"
                        f"Newly added: {summary['added']}\n"
                        f"Already in library: {summary['skipped']}\n"
                        f"Errors: {summary['errors']}",
                    )
                    if summary["missing"]:
                        msg += self._l(
                            f"\nBulunamayan klasör: {summary['missing']}",
                            f"\nMissing folders: {summary['missing']}",
                        )
                    self._show_msg(header, msg, parent=owner if owner.winfo_exists() else self)

                self.after(0, finish)

            threading.Thread(target=worker, daemon=True).start()

        def on_scan_folder(self) -> None:
            folder = filedialog.askdirectory(title=self._l("PDF ve EPUB Klasörü Seçin", "Select PDF & EPUB Folder"))
            if not folder:
                return
            self._run_scan_with_progress([Path(folder)], parent_win=self, title=self._l("Klasör Taranıyor", "Scanning Folder"))

        def on_manage_folders(self) -> None:
            c = self.c
            dlg = tk.Toplevel(self)
            dlg.title(self._l("İzlenen Klasörler", "Watched Folders"))
            dlg.geometry("760x420")
            dlg.minsize(620, 340)
            dlg.configure(bg=c["panel"])
            dlg.transient(self)
            dlg.grab_set()

            tk.Label(
                dlg,
                text=self._l("Kütüphaneye bağlı klasörleri buradan ekleyebilir, taşınan klasörlerin yolunu düzeltebilir veya tümünü tek tıkla tarayabilirsiniz.", "Add library folders, fix paths of moved folders, or update all folders in one click."),
                bg=c["panel"], fg=c["muted"], font=("Segoe UI", 9),
                anchor="w", wraplength=720, justify=tk.LEFT
            ).pack(fill=tk.X, padx=16, pady=(12, 8))

            tree_frame = tk.Frame(dlg, bg=c["panel"])
            tree_frame.pack(fill=tk.BOTH, expand=True, padx=16, pady=(0, 10))

            cols = ("status", "path", "last_scanned")
            ftree = ttk.Treeview(tree_frame, columns=cols, show="headings", selectmode="browse")
            ftree.heading("status", text=self._l("Durum", "Status"))
            ftree.heading("path", text=self._l("Klasör Yolu", "Folder Path"))
            ftree.heading("last_scanned", text=self._l("Son Tarama", "Last Scan"))
            ftree.column("status", width=100, anchor="center")
            ftree.column("path", width=450, anchor="w")
            ftree.column("last_scanned", width=150, anchor="center")

            fscroll = ttk.Scrollbar(tree_frame, orient=tk.VERTICAL, command=ftree.yview)
            ftree.configure(yscrollcommand=fscroll.set)
            ftree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
            fscroll.pack(side=tk.RIGHT, fill=tk.Y)

            def reload_list() -> None:
                ftree.delete(*ftree.get_children())
                for item in self.db.list_watched_folders():
                    exists = resolve_portable_path(item["folder_path"], self.db.db_path).exists()
                    st = self._l("✓ Hazır", "✓ Ready") if exists else self._l("⚠ Bulunamadı", "⚠ Not Found")
                    ftree.insert(
                        "", "end", iid=str(item["id"]),
                        values=(st, item["folder_path"], item["last_scanned"] or "-"),
                    )

            def get_selected_id() -> Optional[int]:
                sel = ftree.selection()
                return int(sel[0]) if sel else None

            def add_folder() -> None:
                folder = filedialog.askdirectory(parent=dlg, title=self._l("İzlenecek Klasörü Seçin", "Select Folder to Watch"))
                if not folder:
                    return
                self.db.add_watched_folder(Path(folder))
                reload_list()
                if self._ask_yes_no(self._l("Klasörü Tara", "Scan Folder"), self._l("Eklenen klasör şimdi taransın mı?", "Scan the added folder now?"), parent=dlg):
                    self._run_scan_with_progress(
                        [Path(folder)], parent_win=dlg, on_done=reload_list, title=self._l("Klasör Taranıyor", "Scanning Folder")
                    )

            def edit_folder_path() -> None:
                fid = get_selected_id()
                if fid is None:
                    self._show_msg(self._l("Seçim Yok", "No Selection"), self._l("Lütfen konumunu düzelteceğiniz klasörü seçin.", "Please select a folder to fix its path."), parent=dlg)
                    return
                new_dir = filedialog.askdirectory(parent=dlg, title=self._l("Yeni / Doğru Klasör Konumunu Seçin", "Select New / Correct Folder Location"))
                if not new_dir:
                    return
                updated = self.db.update_watched_folder_path(fid, Path(new_dir))
                reload_list()
                self.refresh_all()
                self._show_msg(
                    self._l("Klasör Konumu Güncellendi", "Folder Path Updated"),
                    self._l(
                        f"Klasör yolu güncellendi.\nYolu otomatik düzeltilen kitap sayısı: {updated}",
                        f"Folder path updated.\nBooks automatically remapped: {updated}",
                    ),
                    parent=dlg,
                )

            def remove_folder() -> None:
                fid = get_selected_id()
                if fid is None:
                    self._show_msg(self._l("Seçim Yok", "No Selection"), self._l("Lütfen kaldırılacak klasörü seçin.", "Please select a folder to remove."), parent=dlg)
                    return
                fpath = resolve_portable_path(ftree.item(str(fid), "values")[1], self.db.db_path)
                ans = self._ask_yes_no_cancel(
                    self._l("Klasörü Kaldır", "Remove Folder"),
                    self._l(
                        f"'{fpath}' izlenenlerden kaldırılacak.\n\n"
                        "Bu klasördeki kitaplar da raftan (kütüphaneden) kaldırılsın mı?\n"
                        "• Evet: Klasörü ve içindeki kitap kayıtlarını raftan kaldırır (diskteki dosyalar silinmez).\n"
                        "• Hayır: Sadece izlenenler listesinden çıkarır, kitaplar rafta kalır.",
                        f"'{fpath}' will be removed from watched folders.\n\n"
                        "Also remove the books in this folder from the library shelf?\n"
                        "• Yes: Removes the folder and its book records from the shelf (files on disk are not deleted).\n"
                        "• No: Removes only from the watched list; books stay on the shelf.",
                    ),
                    parent=dlg,
                )
                if ans is None:
                    return
                removed_books = 0
                if ans is True:
                    removed_books = self.db.remove_books_in_folder(fpath)
                    self.selected_ids.clear()
                    self._last_clicked_id = None
                    self._clear_book_details()
                self.db.remove_watched_folder(fid)
                reload_list()
                self.refresh_all()
                if ans is True:
                    self._show_msg(
                        self._l("Kaldırıldı", "Removed"),
                        self._l(
                            f"Klasör ve bu klasöre ait {removed_books} kitap raftan kaldırıldı.",
                            f"Removed the folder and {removed_books} book(s) from the shelf.",
                        ),
                        parent=dlg,
                    )

            def scan_selected() -> None:
                fid = get_selected_id()
                if fid is None:
                    self._show_msg(self._l("Seçim Yok", "No Selection"), self._l("Lütfen taranacak klasörü seçin.", "Please select a folder to scan."), parent=dlg)
                    return
                fpath = Path(ftree.item(str(fid), "values")[1])
                if not fpath.exists():
                    self._show_msg(
                        self._l("Klasör Bulunamadı", "Folder Not Found"),
                        self._l(
                            "Bu klasör diskte bulunamıyor. Önce 'Konumu Düzelt' ile yeni yerini seçin.",
                            "This folder cannot be found on disk. Use 'Fix / Change Path' first.",
                        ),
                        parent=dlg,
                    )
                    return
                self._run_scan_with_progress(
                    [fpath], parent_win=dlg, on_done=reload_list, title=self._l("Seçili Klasör Taranıyor", "Scanning Selected Folder")
                )

            def scan_all_folders() -> None:
                folders = self.db.list_watched_folders()
                if not folders:
                    self._show_msg(self._l("Klasör Yok", "No Folders"), self._l("Önce en az bir klasör ekleyin.", "Please add at least one folder first."), parent=dlg)
                    return
                folder_paths = [resolve_portable_path(item["folder_path"], self.db.db_path) for item in folders]
                self._run_scan_with_progress(
                    folder_paths, parent_win=dlg, on_done=reload_list, title=self._l("Tüm Klasörler Güncelleniyor", "Updating All Folders")
                )

            btn_bar = tk.Frame(dlg, bg=c["panel"])
            btn_bar.pack(fill=tk.X, padx=16, pady=(0, 14))

            tk.Button(
                btn_bar, text=self._l("➕ Klasör Ekle", "➕ Add Folder"), command=add_folder,
                bg=c["accent"], fg=c["accent_fg"], relief=tk.FLAT, padx=10, pady=6,
                cursor="hand2", font=("Segoe UI", 9, "bold")
            ).pack(side=tk.LEFT, padx=(0, 6))

            tk.Button(
                btn_bar, text=self._l("✏ Konumu Düzelt / Değiştir", "✏ Fix / Change Path"), command=edit_folder_path,
                bg=c["card"], fg=c["fg"], relief=tk.FLAT, padx=10, pady=6,
                cursor="hand2", font=("Segoe UI", 9)
            ).pack(side=tk.LEFT, padx=(0, 6))

            tk.Button(
                btn_bar, text=self._l("🔄 Seçiliyi Tara", "🔄 Scan Selected"), command=scan_selected,
                bg=c["card"], fg=c["fg"], relief=tk.FLAT, padx=10, pady=6,
                cursor="hand2", font=("Segoe UI", 9)
            ).pack(side=tk.LEFT, padx=(0, 6))

            tk.Button(
                btn_bar, text=self._l("🔄 Tümünü Güncelle", "🔄 Update All"), command=scan_all_folders,
                bg=c["accent"], fg=c["accent_fg"], relief=tk.FLAT, padx=10, pady=6,
                cursor="hand2", font=("Segoe UI", 9, "bold")
            ).pack(side=tk.LEFT, padx=(0, 6))

            tk.Button(
                btn_bar, text=self._l("🗑 Kaldır", "🗑 Remove"), command=remove_folder,
                bg=c["card"], fg=c["fg"], relief=tk.FLAT, padx=10, pady=6,
                cursor="hand2", font=("Segoe UI", 9)
            ).pack(side=tk.RIGHT)

            reload_list()

        def on_add_files(self) -> None:
            paths = filedialog.askopenfilenames(
                title=self._l("Kitap Dosyaları Seçin", "Select Book Files"),
                filetypes=[("E-Kitaplar", "*.pdf *.epub"), ("PDF", "*.pdf"), ("EPUB", "*.epub")],
            )
            if not paths:
                return
            added = 0
            for p in paths:
                book = self.extractor.extract(Path(p))
                _, is_new = self.db.upsert_book(book)
                if is_new:
                    added += 1
            self.refresh_all()
            self.status_lbl.configure(text=self._l(f"{added} yeni kitap eklendi.", f"{added} new book(s) added."))

        def on_save_book(self) -> None:
            if not self.selected_book:
                return
            b = self.selected_book
            b.pub_type = self._pub_type_from_display(str(self.detail_vars["pub_type"].get()))
            b.title = str(self.detail_vars["title"].get()).strip() or b.title
            b.author = str(self.detail_vars["author"].get()).strip() or "Bilinmeyen Yazar"
            b.translator = str(self.detail_vars["translator"].get()).strip()
            b.publisher = str(self.detail_vars["publisher"].get()).strip()
            b.year = str(self.detail_vars["year"].get()).strip()
            b.series = str(self.detail_vars["series"].get()).strip()
            cats_list = parse_categories(str(self.detail_vars["category"].get()))
            b.category = format_categories(cats_list)
            for cname in cats_list:
                self.db.add_category(cname)
            b.isbn = str(self.detail_vars["isbn"].get()).strip()
            b.tags = str(self.detail_vars["tags"].get()).strip()
            b.status = self._status_from_display(str(self.detail_vars["status"].get()))
            b.rating = int(self.detail_vars["rating"].get())
            b.favorite = int(self.detail_vars["favorite"].get())
            b.notes = self.notes_text.get("1.0", tk.END).strip()
            self.db.update_book(b)
            self.refresh_all(reset_scroll=False)
            self.status_lbl.configure(text=self._l(f"Kaydedildi: {b.title}", f"Saved: {b.title}"))
            self._flash_save_buttons()
            short_t = b.title if len(b.title) <= 36 else b.title[:34] + "…"
            self._show_toast(self._l(f"✔  '{short_t}' kaydedildi", f"✔  '{short_t}' saved"))

        def _flash_save_buttons(self) -> None:
            if self._save_flash_after_id is not None:
                try:
                    self.after_cancel(self._save_flash_after_id)
                except Exception:
                    pass
            for btn in (self.btn_save_top, self.btn_save):
                btn.configure(
                    text=self._t("saved"),
                    bg="#059669",
                    fg="#FFFFFF",
                    activebackground="#059669",
                    activeforeground="#FFFFFF",
                )

            def restore() -> None:
                self._save_flash_after_id = None
                c = self.c
                for btn in (self.btn_save_top, self.btn_save):
                    try:
                        btn.configure(
                            text=self._t("save"),
                            bg=c["accent"],
                            fg=c["accent_fg"],
                            activebackground=c["accent"],
                            activeforeground=c["accent_fg"],
                        )
                    except Exception:
                        pass

            self._save_flash_after_id = self.after(1800, restore)

        def _show_toast(self, message: str, duration_ms: int = 2200) -> None:
            if self._toast_after_id is not None:
                try:
                    self.after_cancel(self._toast_after_id)
                except Exception:
                    pass
                self._toast_after_id = None
            if self._toast_widget is not None:
                try:
                    self._toast_widget.destroy()
                except Exception:
                    pass
                self._toast_widget = None

            toast = tk.Frame(
                self, bg="#065F46", highlightthickness=1, highlightbackground="#34D399"
            )
            tk.Label(
                toast, text=message, bg="#065F46", fg="#ECFDF5",
                font=("Segoe UI", 9, "bold"), padx=16, pady=9
            ).pack()
            toast.place(relx=1.0, rely=1.0, x=-22, y=-40, anchor="se")
            toast.lift()
            self._toast_widget = toast

            def hide_toast() -> None:
                self._toast_after_id = None
                if self._toast_widget is not None:
                    try:
                        self._toast_widget.destroy()
                    except Exception:
                        pass
                    self._toast_widget = None

            self._toast_after_id = self.after(duration_ms, hide_toast)

        def on_delete_book(self) -> None:
            ids = list(self.selected_ids)
            if not ids and self.selected_book and self.selected_book.id is not None:
                ids = [self.selected_book.id]
            if not ids:
                return
            if len(ids) == 1:
                b = self.db.get_book(ids[0])
                title = b.title if b else "Seçili kitap"
                msg = self._l(f"'{title}' kütüphaneden kaldırılsın mı?\n(Diskteki PDF/EPUB dosyası silinmez.)", f"Remove '{title}' from the library?\n(The PDF/EPUB file on disk will not be deleted.)")
            else:
                msg = self._l(f"Seçili {len(ids)} kitap kütüphaneden kaldırılsın mı?\n(Diskteki PDF/EPUB dosyaları silinmez.)", f"Remove {len(ids)} selected books from the library?\n(The PDF/EPUB files on disk will not be deleted.)")
            if not self._ask_yes_no(self._l("Kütüphaneden Kaldır", "Remove from Library"), msg):
                return
            removed = self.db.delete_books(ids)
            self.selected_ids.clear()
            self._last_clicked_id = None
            self._clear_book_details()
            self.refresh_all(reset_scroll=False)
            self.status_lbl.configure(text=f"{removed} kitap kütüphaneden kaldırıldı.")

        def _resolve_book_path(self, book: Book) -> Path:
            return resolve_portable_path(book.file_path, self.db.db_path)

        def on_open_book(self) -> None:
            if not self.selected_book:
                return
            resolved = self._resolve_book_path(self.selected_book)
            if not resolved.exists():
                self._show_msg("Dosya Bulunamadı", str(resolved))
                return
            open_with_system(str(resolved))

        def on_open_folder(self) -> None:
            if not self.selected_book:
                return
            parent = self._resolve_book_path(self.selected_book).parent
            if parent.exists():
                open_with_system(str(parent))

        def on_cleanup(self) -> None:
            removed = self.db.remove_missing_files()
            if self.selected_book and self.selected_book.id is not None:
                if self.db.get_book(self.selected_book.id) is None:
                    self.selected_ids.clear()
                    self._clear_book_details()
            self.refresh_all()
            self._show_msg(self._l("Temizlik Tamamlandı", "Cleanup Complete"), self._l(f"Diskte bulunmayan {removed} kayıt silindi.", f"Removed {removed} missing record(s) and orphan covers."))

        def on_export(self) -> None:
            path = filedialog.asksaveasfilename(
                title="Kütüphaneyi Dışa Aktar",
                defaultextension=".csv",
                filetypes=[("CSV Dosyası", "*.csv"), ("JSON Dosyası", "*.json")],
            )
            if not path:
                return
            out = Path(path)
            count = self.db.export_json(out) if out.suffix.lower() == ".json" else self.db.export_csv(out)
            self._show_msg(self._l("Dışa Aktarıldı", "Export Complete"), self._l(f"{count} kitap dışa aktarıldı:\n{out}", f"Exported {count} book(s) to:\n{out}"))

        def on_import(self) -> None:
            path = filedialog.askopenfilename(
                title=self._l("Kütüphane İçeri Aktar (CSV / JSON)", "Import Library (CSV / JSON)"),
                filetypes=[
                    (self._l("CSV veya JSON Dosyası", "CSV or JSON File"), "*.csv *.json"),
                    ("CSV", "*.csv"),
                    ("JSON", "*.json"),
                ],
            )
            if not path:
                return
            inp = Path(path)
            try:
                res = (
                    self.db.import_json(inp)
                    if inp.suffix.lower() == ".json"
                    else self.db.import_csv(inp)
                )
            except Exception as exc:
                self._show_msg(
                    self._l("İçeri Aktarma Hatası", "Import Error"),
                    self._l(f"Dosya okunamadı:\n{exc}", f"Failed to read file:\n{exc}"),
                    kind="error",
                )
                return
            self.refresh_all()
            self._show_msg(
                self._l("İçeri Aktarma Tamamlandı", "Import Complete"),
                self._l(
                    f"Yeni eklenen: {res['added']}\nGüncellenen: {res['updated']}\nAtlanan: {res['skipped']}",
                    f"Added: {res['added']}\nUpdated: {res['updated']}\nSkipped: {res['skipped']}",
                ),
            )

        def _switch_database(self, new_path: Path) -> None:
            resolved = Path(new_path).resolve()
            self.db = LibraryDB(resolved)
            self.extractor = MetadataExtractor(covers_dir=covers_dir_for_db(resolved))
            self.scanner = LibraryScanner(self.db, self.extractor)
            save_db_path(resolved)
            self.photo_cache.clear()
            self.selected_ids.clear()
            self._last_clicked_id = None
            self._clear_book_details()
            self.filter_fmt = self.filter_status = self.filter_author = self.filter_category = self.filter_tag = None
            self.filter_fav = False
            self.refresh_all()

        def on_pick_book_categories(self) -> None:
            if not self.selected_book:
                self._show_msg("Kitap Seçin", "Önce sol veya orta alandan bir kitap seçin.")
                return
            all_cats = self.db.list_categories()
            if not all_cats:
                if self._ask_yes_no(
                    "Kategori Yok",
                    "Henüz kategori oluşturulmamış. Şimdi kategori eklemek ister misiniz?",
                ):
                    self.on_manage_categories()
                return

            c = self.c
            dlg = tk.Toplevel(self)
            dlg.title(f"Kategoriler — {self.selected_book.title[:36]}")
            dlg.geometry("400x420")
            dlg.configure(bg=c["panel"])
            dlg.transient(self)
            dlg.grab_set()

            tk.Label(
                dlg, text="Bu eserin yer alacağı tüm kategorileri işaretleyin:",
                bg=c["panel"], fg=c["muted"], font=("Segoe UI", 9, "bold"), anchor="w"
            ).pack(fill=tk.X, padx=16, pady=(14, 8))

            def apply_selection() -> None:
                chosen = [cname for cname, v in var_map if v.get() == 1]
                self.detail_vars["category"].set(format_categories(chosen))
                self.on_save_book()
                dlg.destroy()

            # Alt buton çubuğunu önce yerleştir ki her zaman görünür kalsın
            btn_bar = tk.Frame(dlg, bg=c["panel"])
            btn_bar.pack(side=tk.BOTTOM, fill=tk.X, padx=16, pady=(6, 14))
            tk.Button(
                btn_bar, text=self._l("✔ Tamam ve Kaydet", "✔ OK & Save"), command=apply_selection,
                bg=c["accent"], fg=c["accent_fg"], relief=tk.FLAT, padx=14, pady=6,
                cursor="hand2", font=("Segoe UI", 9, "bold")
            ).pack(side=tk.RIGHT)
            tk.Button(
                btn_bar, text="İptal", command=dlg.destroy,
                bg=c["card"], fg=c["fg"], relief=tk.FLAT, padx=12, pady=6,
                cursor="hand2", font=("Segoe UI", 9)
            ).pack(side=tk.RIGHT, padx=(0, 8))

            list_wrap = tk.Frame(dlg, bg=c["panel"])
            list_wrap.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=16, pady=(0, 6))

            canvas = tk.Canvas(list_wrap, bg=c["input_bg"], highlightthickness=0, bd=0)
            scroll = ttk.Scrollbar(list_wrap, orient=tk.VERTICAL, command=canvas.yview)
            inner = tk.Frame(canvas, bg=c["input_bg"], padx=10, pady=8)
            win_id = canvas.create_window((0, 0), window=inner, anchor="nw")
            canvas.configure(yscrollcommand=scroll.set)
            canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
            scroll.pack(side=tk.RIGHT, fill=tk.Y)
            inner.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
            canvas.bind("<Configure>", lambda e: canvas.itemconfigure(win_id, width=e.width))

            def _cat_wheel(ev: Any) -> str:
                d = int(-1 * (ev.delta / 120))
                if d == 0:
                    d = -1 if ev.delta > 0 else 1
                canvas.yview_scroll(d, "units")
                return "break"

            dlg.bind("<MouseWheel>", _cat_wheel)

            current_set = set(parse_categories(str(self.detail_vars["category"].get())))
            var_map: List[Tuple[str, tk.IntVar]] = []
            for cname in all_cats:
                depth = cname.count(CATEGORY_SEP)
                leaf = cname.split(CATEGORY_SEP)[-1]
                label = ("    " * depth) + ("📁 " if depth else "📂 ") + leaf
                v = tk.IntVar(value=1 if cname in current_set else 0)
                chk = tk.Checkbutton(
                    inner, text=label, variable=v, anchor="w",
                    bg=c["input_bg"], fg=c["fg"], selectcolor=c["panel"],
                    activebackground=c["input_bg"], activeforeground=c["fg"],
                    font=("Segoe UI", 9), cursor="hand2"
                )
                chk.pack(fill=tk.X, pady=2)
                var_map.append((cname, v))

        def on_manage_categories(self) -> None:
            c = self.c
            dlg = tk.Toplevel(self)
            dlg.title(self._l("Kategori ve Alt Kategori Yönetimi", "Manage Categories & Subcategories"))
            dlg.geometry("480x440")
            dlg.resizable(False, False)
            dlg.configure(bg=c["panel"])
            dlg.transient(self)
            dlg.grab_set()

            tk.Label(
                dlg, text=self._l("Üst Kategori (Ana kategori için boş bırakın):", "Parent Category (leave default for top-level):"),
                bg=c["panel"], fg=c["muted"], font=("Segoe UI", 9, "bold"), anchor="w"
            ).pack(fill=tk.X, padx=16, pady=(14, 2))

            parent_var = tk.StringVar(value="(Ana Kategori)")
            parent_combo = ttk.Combobox(dlg, textvariable=parent_var, state="readonly")
            parent_combo.pack(fill=tk.X, padx=16, pady=(0, 8))

            tk.Label(
                dlg, text=self._l("Kategori / Alt Kategori Adı (örn. Felsefe veya Ahlak Felsefesi):", "Category / Subcategory Name:"),
                bg=c["panel"], fg=c["muted"], font=("Segoe UI", 9, "bold"), anchor="w"
            ).pack(fill=tk.X, padx=16, pady=(2, 4))

            add_row = tk.Frame(dlg, bg=c["panel"])
            add_row.pack(fill=tk.X, padx=16, pady=(0, 10))
            new_var = tk.StringVar()
            ent = tk.Entry(
                add_row, textvariable=new_var, bg=c["input_bg"], fg=c["fg"],
                insertbackground=c["fg"], relief=tk.FLAT, font=("Segoe UI", 10)
            )
            ent.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=4, padx=(0, 6))

            lst = tk.Listbox(
                dlg, bg=c["input_bg"], fg=c["fg"], selectbackground=c["accent"],
                relief=tk.FLAT, font=("Segoe UI", 10), activestyle="none"
            )
            lst.pack(fill=tk.BOTH, expand=True, padx=16, pady=(0, 10))

            def on_list_select(_event: Any = None) -> None:
                sel = lst.curselection()
                if sel:
                    parent_var.set(lst.get(sel[0]))

            lst.bind("<<ListboxSelect>>", on_list_select)

            def reload_cats() -> None:
                cats = self.db.list_categories()
                lst.delete(0, tk.END)
                for name in cats:
                    lst.insert(tk.END, name)
                parent_combo["values"] = ["(Ana Kategori)"] + cats
                if parent_var.get() not in parent_combo["values"]:
                    parent_var.set("(Ana Kategori)")

            def add_cat(_event: Any = None) -> None:
                name = new_var.get().strip()
                if not name:
                    return
                parent = "" if parent_var.get() == "(Ana Kategori)" else parent_var.get()
                self.db.add_category(name, parent=parent)
                new_var.set("")
                reload_cats()
                self.refresh_all()

            def rename_cat() -> None:
                sel = lst.curselection()
                if not sel:
                    return
                old_name = lst.get(sel[0])
                new_name = new_var.get().strip()
                if not new_name:
                    self._show_msg(
                        "Yeni Ad Girin",
                        "Yeniden adlandırmak için üstteki kutuya yeni kategori adını yazıp tekrar tıklayın.",
                        parent=dlg,
                    )
                    return
                self.db.rename_category(old_name, new_name)
                new_var.set("")
                reload_cats()
                self.refresh_all()

            def del_cat() -> None:
                sel = lst.curselection()
                if not sel:
                    return
                name = lst.get(sel[0])
                if not self._ask_yes_no(
                    "Kategoriyi Sil",
                    f"'{name}' kategorisi silinsin mi?\n(İçindeki kitaplar kütüphaneden silinmez.)",
                    parent=dlg,
                ):
                    return
                self.db.delete_category(name)
                if self.filter_category == name:
                    self.filter_category = None
                reload_cats()
                self.refresh_all()

            ent.bind("<Return>", add_cat)
            tk.Button(
                add_row, text=self._l("➕ Ekle", "➕ Add"), command=add_cat,
                bg=c["accent"], fg=c["accent_fg"], relief=tk.FLAT, padx=12, pady=4,
                cursor="hand2", font=("Segoe UI", 9, "bold")
            ).pack(side=tk.RIGHT)

            btn_row = tk.Frame(dlg, bg=c["panel"])
            btn_row.pack(fill=tk.X, padx=16, pady=(0, 14))
            tk.Button(
                btn_row, text=self._l("✏ Seçiliyi Yeniden Adlandır", "✏ Rename Selected"), command=rename_cat,
                bg=c["card"], fg=c["fg"], relief=tk.FLAT, padx=10, pady=5,
                cursor="hand2", font=("Segoe UI", 9)
            ).pack(side=tk.LEFT)
            tk.Button(
                btn_row, text=self._l("🗑 Kategoriyi Sil", "🗑 Delete Category"), command=del_cat,
                bg=c["card"], fg=c["fg"], relief=tk.FLAT, padx=10, pady=5,
                cursor="hand2", font=("Segoe UI", 9)
            ).pack(side=tk.RIGHT)

            reload_cats()
            ent.focus_set()

        def on_change_database(self) -> None:
            c = self.c
            dlg = tk.Toplevel(self)
            dlg.title(self._l("Veritabanı Konumu", "Database Location"))
            dlg.geometry("540x250")
            dlg.resizable(False, False)
            dlg.configure(bg=c["panel"])
            dlg.transient(self)
            dlg.grab_set()

            tk.Label(
                dlg, text=self._l("Aktif Veritabanı:", "Active Database:"), bg=c["panel"], fg=c["muted"],
                font=("Segoe UI", 9, "bold"), anchor="w"
            ).pack(fill=tk.X, padx=18, pady=(16, 2))

            tk.Label(
                dlg, text=str(self.db.db_path), bg=c["input_bg"], fg=c["fg"],
                font=("Segoe UI", 9), anchor="w", padx=10, pady=6, wraplength=480, justify=tk.LEFT
            ).pack(fill=tk.X, padx=18, pady=(0, 14))

            def do_move_copy() -> None:
                path = filedialog.asksaveasfilename(
                    parent=dlg,
                    title="Yeni Veritabanı Konumu Seçin (Kayıtlar Taşınır)",
                    initialfile=self.db.db_path.name,
                    defaultextension=".db",
                    filetypes=[("SQLite Veritabanı", "*.db"), ("Tüm Dosyalar", "*.*")],
                )
                if not path:
                    return
                new_p = Path(path)
                migrate_database(self.db.db_path, new_p)
                self._switch_database(new_p)
                dlg.destroy()
                self._show_msg(
                    "Veritabanı Taşındı",
                    f"Kayıtlar ve kapaklar yeni konuma kopyalandı:\n{new_p}",
                )

            def do_open_existing() -> None:
                path = filedialog.askopenfilename(
                    parent=dlg,
                    title="Mevcut Veritabanı Dosyası Seçin",
                    filetypes=[("SQLite Veritabanı", "*.db"), ("Tüm Dosyalar", "*.*")],
                )
                if not path:
                    return
                self._switch_database(Path(path))
                dlg.destroy()

            def do_create_empty() -> None:
                path = filedialog.asksaveasfilename(
                    parent=dlg,
                    title="Yeni Boş Veritabanı Oluştur",
                    initialfile="yeni_kutuphane.db",
                    defaultextension=".db",
                    filetypes=[("SQLite Veritabanı", "*.db"), ("Tüm Dosyalar", "*.*")],
                )
                if not path:
                    return
                new_p = Path(path)
                if new_p.exists():
                    if not self._ask_yes_no(
                        "Dosya Mevcut",
                        "Bu dosya zaten var. Mevcut veritabanını açmak ister misiniz?",
                        parent=dlg,
                    ):
                        return
                self._switch_database(new_p)
                dlg.destroy()

            tk.Button(
                dlg, text=self._l("📁 Yeni Konum Seç ve Mevcut Kayıtları Kopyala", "📁 Choose New Location & Copy Current Library"),
                command=do_move_copy, bg=c["accent"], fg=c["accent_fg"],
                relief=tk.FLAT, pady=7, cursor="hand2", font=("Segoe UI", 9, "bold")
            ).pack(fill=tk.X, padx=18, pady=4)

            tk.Button(
                dlg, text=self._l("📂 Var Olan Veritabanını Aç (.db)", "📂 Open Existing Database (.db)"),
                command=do_open_existing, bg=c["card"], fg=c["fg"],
                relief=tk.FLAT, pady=7, cursor="hand2", font=("Segoe UI", 9)
            ).pack(fill=tk.X, padx=18, pady=4)

            tk.Button(
                dlg, text=self._l("✨ Yeni Boş Kütüphane Oluştur (.db)", "✨ Create New Empty Library (.db)"),
                command=do_create_empty, bg=c["card"], fg=c["fg"],
                relief=tk.FLAT, pady=7, cursor="hand2", font=("Segoe UI", 9)
            ).pack(fill=tk.X, padx=18, pady=4)

        # ---------------- Dahili Hızlı Okuyucu ----------------
        def on_apa7_citation(self) -> None:
            if not self.selected_book:
                self._show_msg(
                    self._l("Kitap Seçin", "Select a Book"),
                    self._l("Önce kütüphaneden bir kitap seçin.", "Please select a book from the library first."),
                )
                return
            book = self.selected_book
            c = self.c

            dlg = tk.Toplevel(self)
            dlg.title(
                self._l(
                    f"APA 7 Kaynakça & Künye — {book.title[:40]}",
                    f"APA 7 Citation & Imprint — {book.title[:40]}",
                )
            )
            dlg.geometry("680x700")
            dlg.minsize(680, 700)
            dlg.configure(bg=c["panel"])
            dlg.transient(self)

            # Alt buton çubuğunu önce sabitle
            btn_bar = tk.Frame(dlg, bg=c["panel"], padx=16, pady=10)
            btn_bar.pack(side=tk.BOTTOM, fill=tk.X)

            form = tk.Frame(dlg, bg=c["panel"], padx=16, pady=10)
            form.pack(fill=tk.X)

            init_pt = book.pub_type if book.pub_type in PUB_TYPES else "Kitap"
            vars_map: Dict[str, tk.StringVar] = {
                "pub_type": tk.StringVar(value=self._pub_type_to_display(init_pt)),
                "author": tk.StringVar(value="" if normalize_tr(book.author) == "bilinmeyen yazar" else book.author),
                "translator": tk.StringVar(value=book.translator),
                "year": tk.StringVar(value=book.year),
                "title": tk.StringVar(value=book.title),
                "container": tk.StringVar(value=book.series),
                "editor": tk.StringVar(value=""),
                "publisher": tk.StringVar(value=book.publisher),
                "volume": tk.StringVar(value=""),
                "issue": tk.StringVar(value=""),
                "pages": tk.StringVar(value=""),
                "edition": tk.StringVar(value=""),
                "doi_url": tk.StringVar(value=""),
                "isbn": tk.StringVar(value=book.isbn),
            }

            # Satır 0: Yayın Türü seçici
            tk.Label(
                form, text=self._l("Yayın Türü", "Publication Type"),
                bg=c["panel"], fg="#60A5FA", font=("Segoe UI", 8, "bold"), anchor="w"
            ).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 2))
            pt_combo = ttk.Combobox(
                form, textvariable=vars_map["pub_type"],
                values=[self._pub_type_to_display(pt) for pt in PUB_TYPES],
                state="readonly",
            )
            pt_combo.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(0, 6))

            def add_grid_entry(row: int, col: int, colspan: int, label_txt: str, key: str) -> tk.Label:
                lbl = tk.Label(
                    form, text=label_txt, bg=c["panel"], fg=c["muted"],
                    font=("Segoe UI", 8, "bold"), anchor="w"
                )
                lbl.grid(row=row, column=col, columnspan=colspan, sticky="w", padx=(0 if col == 0 else 8, 0), pady=(4, 1))
                ent = tk.Entry(
                    form, textvariable=vars_map[key], bg=c["input_bg"], fg=c["fg"],
                    insertbackground=c["fg"], relief=tk.FLAT, font=("Segoe UI", 9)
                )
                ent.grid(row=row + 1, column=col, columnspan=colspan, sticky="ew", padx=(0 if col == 0 else 8, 0), ipady=3)
                return lbl

            add_grid_entry(2, 0, 2, self._l("Yazar(lar) (örn. Ahmet Yılmaz, Zeynep Kaya)", "Author(s) (e.g. John Smith, Jane Doe)"), "author")
            add_grid_entry(4, 0, 2, self._l("Eser / Makale / Bölüm Başlığı", "Book / Article / Chapter Title"), "title")
            add_grid_entry(6, 0, 1, self._l("Basım Yılı (örn. 2024)", "Publication Year (e.g. 2024)"), "year")
            add_grid_entry(6, 1, 1, self._l("Çevirmen (isteğe bağlı)", "Translator (optional)"), "translator")
            lbl_cont = add_grid_entry(8, 0, 1, self._l("Dergi / Ana Kitap / Konferans / Kurum", "Journal / Book / Conference / Org"), "container")
            add_grid_entry(8, 1, 1, self._l("Editör (Kitap Bölümü / Ansiklopedi)", "Editor (Chapter / Encyclopedia)"), "editor")
            add_grid_entry(10, 0, 1, self._l("Yayınevi", "Publisher"), "publisher")
            lbl_ed = add_grid_entry(10, 1, 1, self._l("Baskı / Tür Notu (örn. 2. bs.)", "Edition / Type Note (e.g. 2nd ed.)"), "edition")

            # Cilt, Sayı, Sayfa Aralığı, DOI/URL yan yana 2 satır
            sub_row = tk.Frame(form, bg=c["panel"])
            sub_row.grid(row=12, column=0, columnspan=2, sticky="ew", pady=(4, 0))
            for idx_s, (s_lbl, s_key) in enumerate([
                (self._l("Cilt", "Volume"), "volume"),
                (self._l("Sayı", "Issue"), "issue"),
                (self._l("Sayfa Aralığı (15-40)", "Pages (15-40)"), "pages"),
                ("ISBN", "isbn"),
            ]):
                box = tk.Frame(sub_row, bg=c["panel"])
                box.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0 if idx_s == 0 else 6, 0))
                tk.Label(box, text=s_lbl, bg=c["panel"], fg=c["muted"], font=("Segoe UI", 8, "bold"), anchor="w").pack(fill=tk.X)
                tk.Entry(
                    box, textvariable=vars_map[s_key], bg=c["input_bg"], fg=c["fg"],
                    insertbackground=c["fg"], relief=tk.FLAT, font=("Segoe UI", 9)
                ).pack(fill=tk.X, ipady=3)

            add_grid_entry(14, 0, 2, self._l("DOI veya URL (isteğe bağlı, https://...)", "DOI or URL (optional, https://...)"), "doi_url")
            form.columnconfigure(0, weight=1)
            form.columnconfigure(1, weight=1)

            out_frame = tk.Frame(dlg, bg=c["panel"], padx=16)
            out_frame.pack(fill=tk.BOTH, expand=True, pady=(6, 4))

            ref_head = tk.Frame(out_frame, bg=c["panel"])
            ref_head.pack(fill=tk.X, pady=(2, 3))
            tk.Label(
                ref_head, text=self._l("APA 7 Kaynakça Gösterimi:", "APA 7 Reference:"),
                bg=c["panel"], fg="#60A5FA", font=("Segoe UI", 9, "bold"), anchor="w"
            ).pack(side=tk.LEFT)
            btn_copy_ref_icon = tk.Button(
                ref_head, text="📋",
                bg=c["card"], fg=c["fg"], activebackground=c["accent"], activeforeground=c["accent_fg"],
                relief=tk.FLAT, padx=6, pady=1, cursor="hand2", font=("Segoe UI", 9)
            )
            btn_copy_ref_icon.pack(side=tk.LEFT, padx=(8, 0))

            ref_txt = tk.Text(
                out_frame, width=40, height=3, wrap=tk.WORD, bg=c["input_bg"], fg=c["fg"],
                relief=tk.FLAT, font=("Georgia", 10), padx=10, pady=8
            )
            ref_txt.tag_configure("italic", font=("Georgia", 10, "italic"))
            ref_txt.pack(fill=tk.X)

            intext_var = tk.StringVar()
            in_head = tk.Frame(out_frame, bg=c["panel"])
            in_head.pack(fill=tk.X, pady=(8, 3))
            tk.Label(
                in_head, text=self._l("Metin İçi Atıf:", "In-Text Citation:"),
                bg=c["panel"], fg=c["muted"], font=("Segoe UI", 8, "bold"), anchor="w"
            ).pack(side=tk.LEFT)
            btn_copy_in_icon = tk.Button(
                in_head, text="📋",
                bg=c["card"], fg=c["fg"], activebackground=c["accent"], activeforeground=c["accent_fg"],
                relief=tk.FLAT, padx=6, pady=1, cursor="hand2", font=("Segoe UI", 9)
            )
            btn_copy_in_icon.pack(side=tk.LEFT, padx=(8, 0))

            intext_entry = tk.Entry(
                out_frame, textvariable=intext_var, bg=c["input_bg"], fg=c["fg"],
                relief=tk.FLAT, font=("Georgia", 10), state="readonly", readonlybackground=c["input_bg"]
            )
            intext_entry.pack(fill=tk.X, ipady=4)

            current_ref = {"text": ""}

            def update_preview(*_args: Any) -> None:
                ptype = self._pub_type_from_display(vars_map["pub_type"].get())
                # Bağlama göre yardımcı alan etiketlerini netleştir
                cont_hints = {
                    "Makale": self._l("Dergi Adı", "Journal Name"),
                    "Kitap Bölümü": self._l("Ana Kitap Adı", "Book Title"),
                    "Ansiklopedi / Sözlük Maddesi": self._l("Ansiklopedi / Sözlük Adı", "Encyclopedia / Dictionary Title"),
                    "Tez": self._l("Üniversite / Enstitü Adı", "University / Institution"),
                    "Bildiri": self._l("Konferans / Sempozyum Adı", "Conference / Symposium Name"),
                    "Rapor": self._l("Kurum Adı", "Organization / Agency"),
                    "Web Sayfası": self._l("Web Sitesi Adı", "Website Name"),
                }
                lbl_cont.configure(text=cont_hints.get(ptype, self._l("Dergi / Ana Kitap / Kurum", "Journal / Container / Org")))
                ed_hints = {
                    "Tez": self._l("Tez Türü (Yüksek lisans / Doktora tezi)", "Thesis Type (Master's / Doctoral)"),
                    "Bildiri": self._l("Sunum Türü (Sözlü bildiri / Poster)", "Presentation Type (Paper / Poster)"),
                    "Rapor": self._l("Rapor No. (örn. Rapor No. 12)", "Report No. (e.g. Report No. 12)"),
                }
                lbl_ed.configure(text=ed_hints.get(ptype, self._l("Baskı (isteğe bağlı, örn. 2. bs.)", "Edition (optional, e.g. 2nd ed.)")))

                ref, intext = format_apa7_citation(
                    vars_map["author"].get(),
                    vars_map["year"].get(),
                    vars_map["title"].get(),
                    vars_map["publisher"].get(),
                    vars_map["edition"].get(),
                    vars_map["translator"].get(),
                    lang=self.lang,
                    pub_type=ptype,
                    container=vars_map["container"].get(),
                    editor=vars_map["editor"].get(),
                    volume=vars_map["volume"].get(),
                    issue=vars_map["issue"].get(),
                    pages=vars_map["pages"].get(),
                    doi_url=vars_map["doi_url"].get(),
                )
                current_ref["text"] = ref
                intext_var.set(intext)
                ref_txt.configure(state=tk.NORMAL)
                ref_txt.delete("1.0", tk.END)

                # APA 7 kuralına göre italik olacak parçayı belirle
                italic_target = ""
                if ptype in ("Makale", "Kitap Bölümü", "Ansiklopedi / Sözlük Maddesi"):
                    italic_target = vars_map["container"].get().strip().rstrip(".")
                else:
                    italic_target = vars_map["title"].get().strip().rstrip(".")

                if italic_target and italic_target in ref:
                    idx = ref.index(italic_target)
                    ref_txt.insert(tk.END, ref[:idx])
                    ref_txt.insert(tk.END, italic_target, "italic")
                    ref_txt.insert(tk.END, ref[idx + len(italic_target):])
                else:
                    ref_txt.insert(tk.END, ref)
                ref_txt.configure(state=tk.DISABLED)

            for v in vars_map.values():
                v.trace_add("write", update_preview)

            def auto_scan_imprint() -> None:
                info = extract_book_imprint(book, db_path=self.db.db_path)
                for k in ("author", "translator", "year", "title", "publisher", "isbn", "edition"):
                    if info.get(k) and not vars_map[k].get().strip():
                        vars_map[k].set(info[k])
                update_preview()
                self._show_msg(
                    self._l("Künye Tarandı", "Imprint Scanned"),
                    self._l(
                        "Kitabın ilk sayfalarından bulunan eksik künye bilgileri forma dolduruldu. Gerekirse elle düzeltebilirsiniz.",
                        "Missing imprint details found in the first pages have been filled in. You can edit them if needed.",
                    ),
                    parent=dlg,
                )

            def save_imprint_to_book() -> None:
                book.pub_type = self._pub_type_from_display(vars_map["pub_type"].get())
                book.author = vars_map["author"].get().strip() or "Bilinmeyen Yazar"
                book.translator = vars_map["translator"].get().strip()
                book.year = vars_map["year"].get().strip()
                book.title = vars_map["title"].get().strip() or book.title
                book.publisher = vars_map["publisher"].get().strip()
                book.isbn = vars_map["isbn"].get().strip()
                if vars_map["container"].get().strip():
                    book.series = vars_map["container"].get().strip()
                self.db.update_book(book)
                self._show_book_details(book)
                self.refresh_all(reset_scroll=False)
                self._show_msg(
                    self._l("Kaydedildi", "Saved"),
                    self._l("Künye ve yayın türü bilgileri kitaba kaydedildi.", "Imprint and publication type saved to the book."),
                    parent=dlg,
                )

            def copy_text(val: str, label: str, icon_btn: Optional[tk.Button] = None) -> None:
                self.clipboard_clear()
                self.clipboard_append(val)
                self.update()
                self.status_lbl.configure(text=self._l(f"{label} panoya kopyalandı.", f"{label} copied to clipboard."))
                if icon_btn is not None:
                    icon_btn.configure(text="✔", bg="#059669", fg="#FFFFFF")
                    dlg.after(
                        1200,
                        lambda b=icon_btn: b.configure(text="📋", bg=c["card"], fg=c["fg"]) if b.winfo_exists() else None,
                    )

            def bind_copy_menu(widget: tk.Widget, getter: Callable[[], str], label: str, icon_btn: tk.Button) -> None:
                def popup(ev: Any) -> None:
                    m = tk.Menu(
                        dlg, tearoff=0, bg=c["panel"], fg=c["fg"],
                        activebackground=c["accent"], activeforeground=c["accent_fg"],
                        font=("Segoe UI", 9)
                    )
                    m.add_command(label=self._l("📋 Kopyala", "📋 Copy"), command=lambda: copy_text(getter(), label, icon_btn))
                    try:
                        m.tk_popup(ev.x_root, ev.y_root)
                    finally:
                        m.grab_release()
                widget.bind("<Button-3>", popup)

            btn_copy_ref_icon.configure(command=lambda: copy_text(current_ref["text"], self._l("APA 7 kaynakçası", "APA 7 reference"), btn_copy_ref_icon))
            btn_copy_in_icon.configure(command=lambda: copy_text(intext_var.get(), self._l("Metin içi atıf", "In-text citation"), btn_copy_in_icon))
            bind_copy_menu(ref_txt, lambda: current_ref["text"], self._l("APA 7 kaynakçası", "APA 7 reference"), btn_copy_ref_icon)
            bind_copy_menu(intext_entry, intext_var.get, self._l("Metin içi atıf", "In-text citation"), btn_copy_in_icon)

            tk.Button(
                btn_bar, text=self._l("🔍 Künyeyi Kitaptan Tara", "🔍 Scan Imprint from Book"), command=auto_scan_imprint,
                bg=c["card"], fg=c["fg"], relief=tk.FLAT, padx=10, pady=6,
                cursor="hand2", font=("Segoe UI", 9)
            ).pack(side=tk.LEFT, padx=(0, 6))

            tk.Button(
                btn_bar, text=self._l("💾 Künyeyi Kaydet", "💾 Save Imprint"), command=save_imprint_to_book,
                bg=c["card"], fg=c["fg"], relief=tk.FLAT, padx=10, pady=6,
                cursor="hand2", font=("Segoe UI", 9)
            ).pack(side=tk.LEFT, padx=(0, 6))

            tk.Button(
                btn_bar, text=self._l("📋 Kaynakçayı Kopyala", "📋 Copy Reference"),
                command=lambda: copy_text(current_ref["text"], self._l("APA 7 kaynakçası", "APA 7 reference"), btn_copy_ref_icon),
                bg=c["accent"], fg=c["accent_fg"], relief=tk.FLAT, padx=12, pady=6,
                cursor="hand2", font=("Segoe UI", 9, "bold")
            ).pack(side=tk.RIGHT)

            tk.Button(
                btn_bar, text=self._l("📋 Metin İçi Kopyala", "📋 Copy In-Text"),
                command=lambda: copy_text(intext_var.get(), self._l("Metin içi atıf", "In-text citation"), btn_copy_in_icon),
                bg=c["card"], fg=c["fg"], relief=tk.FLAT, padx=10, pady=6,
                cursor="hand2", font=("Segoe UI", 9)
            ).pack(side=tk.RIGHT, padx=(0, 6))

            update_preview()

        def on_fulltext_search(self, target_books_override: Optional[List[Book]] = None) -> None:
            c = self.c
            dlg = tk.Toplevel(self)
            is_override = bool(target_books_override)
            dlg_title = (
                self._l(
                    f"Seçili {len(target_books_override)} Eserde Metin Arama",
                    f"Search Inside {len(target_books_override)} Selected Books",
                )
                if target_books_override
                else self._l("Kitap İçi (Tam Metin) Arama", "Full-Text Search Inside Books")
            )
            dlg.title(dlg_title)
            dlg.geometry("940x610")
            dlg.minsize(740, 460)
            dlg.configure(bg=c["panel"])
            dlg.transient(self)

            top = tk.Frame(dlg, bg=c["panel"], padx=14, pady=12)
            top.pack(fill=tk.X)

            q_var = tk.StringVar(value=self._get_search_query())
            q_entry = tk.Entry(
                top, textvariable=q_var, bg=c["input_bg"], fg=c["fg"],
                insertbackground=c["fg"], relief=tk.FLAT, font=("Segoe UI", 10)
            )
            q_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=5, padx=(0, 8))

            selected_search_cats: List[str] = (
                [self.filter_category] if self.filter_category else []
            )
            sc_cats = self._l("Seçili Kategoriler", "Selected Categories")
            sc_view = self._l("Mevcut Görünüm", "Current View")
            sc_all = self._l("Tüm Kütüphane", "All Library")
            if is_override:
                scope_options = [
                    self._l(
                        f"Seçili Eserler ({len(target_books_override or [])})",
                        f"Selected Books ({len(target_books_override or [])})",
                    )
                ]
                scope_var = tk.StringVar(value=scope_options[0])
            else:
                scope_options = [sc_cats, sc_view, sc_all]
                scope_var = tk.StringVar(value=sc_cats if selected_search_cats else sc_all)

            scope_combo = ttk.Combobox(
                top, textvariable=scope_var,
                values=scope_options, state="readonly", width=20
            )
            scope_combo.pack(side=tk.LEFT, padx=(0, 6))

            cat_summary_lbl = tk.Label(
                dlg, text="", bg=c["panel"], fg="#60A5FA",
                font=("Segoe UI", 8, "bold"), anchor="w", padx=14
            )

            def update_cat_summary() -> None:
                if is_override and target_books_override:
                    names = ", ".join(b.title[:26] for b in target_books_override[:3])
                    extra = f" (+{len(target_books_override) - 3} eser daha)" if len(target_books_override) > 3 else ""
                    cat_summary_lbl.configure(text=f"Hedef Eserler: {names}{extra}")
                elif scope_var.get() == sc_cats:
                    if selected_search_cats:
                        cat_summary_lbl.configure(
                            text=f"{sc_cats} ({len(selected_search_cats)}): " + " | ".join(selected_search_cats)
                        )
                    else:
                        cat_summary_lbl.configure(
                            text=self._l(
                                "Kategori seçilmedi — '📂 Kategori Seç' ile bir veya birden fazla kategori seçin.",
                                "No category selected — click '📂 Pick Categories' to select one or more.",
                            )
                        )
                else:
                    cat_summary_lbl.configure(text="")

            def pick_search_categories() -> None:
                all_cats = self.db.list_categories()
                if not all_cats:
                    self._show_msg("Kategori Yok", "Henüz oluşturulmuş kategori yok.", parent=dlg)
                    return
                cdlg = tk.Toplevel(dlg)
                cdlg.title(self._l("Arama Yapılacak Kategorileri Seçin", "Select Categories to Search"))
                cdlg.geometry("400x420")
                cdlg.configure(bg=c["panel"])
                cdlg.transient(dlg)
                cdlg.grab_set()

                tk.Label(
                    cdlg, text=self._l("Metin araması yapılacak tek veya birden fazla kategoriyi işaretleyin:", "Check one or more categories to search inside:"),
                    bg=c["panel"], fg=c["muted"], font=("Segoe UI", 9, "bold"), anchor="w", wraplength=365
                ).pack(fill=tk.X, padx=16, pady=(12, 6))

                vmap: List[Tuple[str, tk.IntVar]] = []

                def apply_cats() -> None:
                    selected_search_cats.clear()
                    selected_search_cats.extend([cn for cn, v in vmap if v.get() == 1])
                    scope_var.set(sc_cats)
                    update_cat_summary()
                    cdlg.destroy()

                bbar = tk.Frame(cdlg, bg=c["panel"])
                bbar.pack(side=tk.BOTTOM, fill=tk.X, padx=16, pady=(6, 12))
                tk.Button(
                    bbar, text=self._l("✔ Tamam", "✔ OK"), command=apply_cats,
                    bg=c["accent"], fg=c["accent_fg"], relief=tk.FLAT, padx=14, pady=5,
                    cursor="hand2", font=("Segoe UI", 9, "bold")
                ).pack(side=tk.RIGHT)
                tk.Button(
                    bbar, text=self._l("İptal", "Cancel"), command=cdlg.destroy,
                    bg=c["card"], fg=c["fg"], relief=tk.FLAT, padx=12, pady=5,
                    cursor="hand2", font=("Segoe UI", 9)
                ).pack(side=tk.RIGHT, padx=(0, 8))

                lwrap = tk.Frame(cdlg, bg=c["panel"])
                lwrap.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=16, pady=(0, 6))
                ccv = tk.Canvas(lwrap, bg=c["input_bg"], highlightthickness=0, bd=0)
                cscr = ttk.Scrollbar(lwrap, orient=tk.VERTICAL, command=ccv.yview)
                cinn = tk.Frame(ccv, bg=c["input_bg"], padx=10, pady=8)
                cwid = ccv.create_window((0, 0), window=cinn, anchor="nw")
                ccv.configure(yscrollcommand=cscr.set)
                ccv.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
                cscr.pack(side=tk.RIGHT, fill=tk.Y)
                cinn.bind("<Configure>", lambda e: ccv.configure(scrollregion=ccv.bbox("all")))
                ccv.bind("<Configure>", lambda e: ccv.itemconfigure(cwid, width=e.width))
                cdlg.bind("<MouseWheel>", lambda ev: (ccv.yview_scroll(int(-1 * (ev.delta / 120)) or (-1 if ev.delta > 0 else 1), "units"), "break")[1])

                cur_set = set(selected_search_cats)
                for cname in all_cats:
                    depth = cname.count(CATEGORY_SEP)
                    leaf = cname.split(CATEGORY_SEP)[-1]
                    lbl = ("    " * depth) + ("📁 " if depth else "📂 ") + leaf
                    v = tk.IntVar(value=1 if cname in cur_set else 0)
                    tk.Checkbutton(
                        cinn, text=lbl, variable=v, anchor="w",
                        bg=c["input_bg"], fg=c["fg"], selectcolor=c["panel"],
                        activebackground=c["input_bg"], activeforeground=c["fg"],
                        font=("Segoe UI", 9), cursor="hand2"
                    ).pack(fill=tk.X, pady=2)
                    vmap.append((cname, v))

            if not is_override:
                tk.Button(
                    top, text=self._l("📂 Kategori Seç", "📂 Pick Categories"), command=pick_search_categories,
                    bg=c["card"], fg=c["fg"], relief=tk.FLAT, padx=10, pady=5,
                    cursor="hand2", font=("Segoe UI", 9)
                ).pack(side=tk.LEFT, padx=(0, 6))
                scope_combo.bind("<<ComboboxSelected>>", lambda e: update_cat_summary())

            cat_summary_lbl.pack(fill=tk.X, pady=(0, 6))
            update_cat_summary()

            cancel_ref: Dict[str, Optional[threading.Event]] = {"ev": None}
            hit_map: Dict[str, Tuple[Book, int]] = {}

            prog_row = tk.Frame(dlg, bg=c["panel"], padx=14)
            prog_row.pack(fill=tk.X, pady=(0, 6))
            pb_var = tk.DoubleVar(value=0.0)
            pb = ttk.Progressbar(
                prog_row, orient=tk.HORIZONTAL, mode="determinate",
                maximum=100.0, variable=pb_var, style="BisSplash.Horizontal.TProgressbar"
            )
            pb.pack(fill=tk.X, pady=(0, 4))
            lbl_info = tk.Label(
                prog_row, text=self._l("Aranacak kelime veya ifadeyi yazıp 'Ara' butonuna basın.", "Type a word or phrase and click 'Search'."),
                bg=c["panel"], fg=c["muted"], font=("Segoe UI", 9), anchor="w"
            )
            lbl_info.pack(fill=tk.X)

            tree_wrap = tk.Frame(dlg, bg=c["panel"], padx=14)
            tree_wrap.pack(fill=tk.BOTH, expand=True, pady=(0, 8))
            cols = ("title", "author", "fmt", "loc", "snippet")
            rtree = ttk.Treeview(tree_wrap, columns=cols, show="headings", selectmode="browse")
            rtree.heading("title", text=self._l("Kitap", "Book"))
            rtree.heading("author", text=self._l("Yazar", "Author"))
            rtree.heading("fmt", text="Format")
            rtree.heading("loc", text=self._l("Konum", "Location"))
            rtree.heading("snippet", text=self._l("Eşleşen Metin", "Matched Text"))
            rtree.column("title", width=190, anchor="w")
            rtree.column("author", width=120, anchor="w")
            rtree.column("fmt", width=55, anchor="center")
            rtree.column("loc", width=115, anchor="w")
            rtree.column("snippet", width=390, anchor="w")
            rscroll = ttk.Scrollbar(tree_wrap, orient=tk.VERTICAL, command=rtree.yview)
            rtree.configure(yscrollcommand=rscroll.set)
            rtree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
            rscroll.pack(side=tk.RIGHT, fill=tk.Y)

            active_query_ref = {"q": ""}

            def open_selected_hit(use_builtin: bool = True) -> None:
                sel = rtree.selection()
                if not sel or sel[0] not in hit_map:
                    return
                book, page_idx = hit_map[sel[0]]
                self.select_book(book)
                if use_builtin:
                    self.on_builtin_reader(start_index=page_idx, highlight_query=active_query_ref["q"])
                else:
                    self.on_open_book()

            rtree.bind("<Double-1>", lambda e: open_selected_hit(True))

            bot = tk.Frame(dlg, bg=c["panel"], padx=14, pady=10)
            bot.pack(fill=tk.X)
            tk.Button(
                bot, text=self._l("👁 Eşleşen Sayfayı Dahili Okuyucuda Aç", "👁 Open Matched Page in Built-in Reader"),
                command=lambda: open_selected_hit(True),
                bg=c["accent"], fg=c["accent_fg"], relief=tk.FLAT, padx=12, pady=6,
                cursor="hand2", font=("Segoe UI", 9, "bold")
            ).pack(side=tk.LEFT, padx=(0, 8))
            tk.Button(
                bot, text=self._l("📖 Varsayılan Uygulamada Aç", "📖 Open in Default App"),
                command=lambda: open_selected_hit(False),
                bg=c["card"], fg=c["fg"], relief=tk.FLAT, padx=12, pady=6,
                cursor="hand2", font=("Segoe UI", 9)
            ).pack(side=tk.LEFT)

            def stop_search() -> None:
                if cancel_ref["ev"] is not None:
                    cancel_ref["ev"].set()
                    lbl_info.configure(text="Arama durduruluyor...")

            btn_stop = tk.Button(
                top, text=self._l("⏹ Durdur", "⏹ Stop"), command=stop_search, state=tk.DISABLED,
                bg=c["card"], fg=c["fg"], relief=tk.FLAT, padx=10, pady=5,
                cursor="hand2", font=("Segoe UI", 9)
            )

            def resolve_target_books() -> List[Book]:
                if is_override and target_books_override is not None:
                    return list(target_books_override)
                sc = scope_var.get()
                if sc == sc_view:
                    return list(self.books)
                if sc == sc_cats:
                    if not selected_search_cats:
                        return []
                    seen_ids = set()
                    matched: List[Book] = []
                    for cat in selected_search_cats:
                        for b in self.db.list_books(category=cat):
                            if b.id not in seen_ids:
                                seen_ids.add(b.id)
                                matched.append(b)
                    return matched
                return self.db.list_books()

            def start_search(_event: Any = None) -> None:
                query = q_var.get().strip()
                active_query_ref["q"] = query
                if len(query) < 2:
                    self._show_msg("Kısa Arama", "Lütfen en az 2 karakter girin.", parent=dlg)
                    return
                if not is_override and scope_var.get() == sc_cats and not selected_search_cats:
                    self._show_msg(
                        "Kategori Seçin",
                        "Lütfen önce '📂 Kategori Seç' butonuyla bir veya birden fazla kategori seçin.",
                        parent=dlg,
                    )
                    return
                if cancel_ref["ev"] is not None:
                    cancel_ref["ev"].set()

                ev = threading.Event()
                cancel_ref["ev"] = ev
                rtree.delete(*rtree.get_children())
                hit_map.clear()
                pb_var.set(0.0)
                btn_stop.configure(state=tk.NORMAL)

                target_books = resolve_target_books()
                total = len(target_books)
                if total == 0:
                    lbl_info.configure(text="Seçili kapsamda taranacak kitap bulunamadı.")
                    btn_stop.configure(state=tk.DISABLED)
                    return

                def worker() -> None:
                    found_hits = 0
                    found_books = 0
                    for idx, book in enumerate(target_books, start=1):
                        if ev.is_set():
                            break
                        rem = total - idx
                        pct = int((idx / total) * 100)
                        self.after(
                            0,
                            lambda i=idx, r=rem, p=pct, t=book.title, fh=found_hits, fb=found_books: (
                                pb_var.set(p),
                                lbl_info.configure(
                                    text=self._l(f"Taranan: {i}/{total} (Kalan: {r}) | Bulunan: {fh} eşleşme ({fb} kitap) — {t[:36]}", f"Scanned: {i}/{total} (Remaining: {r}) | Found: {fh} match(es) ({fb} books) — {t[:36]}")
                                ),
                            ) if dlg.winfo_exists() else None,
                        )
                        hits = search_book_fulltext(book, query, max_hits=5, cancel_event=ev, db_path=self.db.db_path)
                        if hits:
                            found_books += 1
                            for p_idx, loc_lbl, snip in hits:
                                found_hits += 1
                                iid = f"h_{found_hits}"
                                hit_map[iid] = (book, p_idx)
                                self.after(
                                    0,
                                    lambda key=iid, b=book, lc=loc_lbl, sn=snip: (
                                        rtree.insert("", "end", iid=key, values=(b.title, b.author, b.fmt, lc, sn))
                                    ) if dlg.winfo_exists() else None,
                                )

                    def done_ui() -> None:
                        if not dlg.winfo_exists():
                            return
                        btn_stop.configure(state=tk.DISABLED)
                        pb_var.set(100.0 if not ev.is_set() else pb_var.get())
                        status_txt = self._l("Arama durduruldu", "Search stopped") if ev.is_set() else self._l("Arama tamamlandı", "Search complete")
                        lbl_info.configure(
                            text=self._l(f"{status_txt} — {found_hits} eşleşme ({found_books} kitapta). Açmak için sonuca çift tıklayın.", f"{status_txt} — {found_hits} match(es) in {found_books} book(s). Double-click a result to open.")
                        )

                    self.after(0, done_ui)

                threading.Thread(target=worker, daemon=True).start()

            btn_go = tk.Button(
                top, text=self._l("🔎 Ara", "🔎 Search"), command=start_search,
                bg=c["accent"], fg=c["accent_fg"], relief=tk.FLAT, padx=14, pady=5,
                cursor="hand2", font=("Segoe UI", 9, "bold")
            )
            btn_go.pack(side=tk.LEFT, padx=(0, 6))
            btn_stop.pack(side=tk.LEFT)

            q_entry.bind("<Return>", start_search)
            dlg.protocol("WM_DELETE_WINDOW", lambda: (stop_search(), dlg.destroy()))
            q_entry.focus_set()

        def on_builtin_reader(self, start_index: int = 0, highlight_query: str = "") -> None:
            if not self.selected_book:
                return
            fpath = self._resolve_book_path(self.selected_book)
            if not fpath.exists():
                self._show_msg("Dosya Bulunamadı", str(fpath))
                return

            win = tk.Toplevel(self)
            win.title(f"Okuyucu — {self.selected_book.title}")
            win.geometry("880x720")
            win.configure(bg=self.c["bg"])

            if self.selected_book.fmt == "EPUB":
                self._open_epub_reader(win, fpath, start_index=start_index, highlight_query=highlight_query)
            else:
                self._open_pdf_reader(win, fpath, start_index=start_index, highlight_query=highlight_query)

        def _open_epub_reader(self, win: tk.Toplevel, fpath: Path, start_index: int = 0, highlight_query: str = "") -> None:
            chapters = read_epub_chapters(fpath)
            if not chapters:
                tk.Label(win, text="EPUB içeriği okunamadı.", bg=self.c["bg"], fg=self.c["fg"]).pack(pady=40)
                return

            top = tk.Frame(win, bg=self.c["panel"], padx=10, pady=8)
            top.pack(fill=tk.X)

            idx_var = tk.IntVar(value=0)
            chap_names = [f"{i + 1}. {t}" for i, (t, _) in enumerate(chapters)]
            combo = ttk.Combobox(top, values=chap_names, state="readonly", width=48)
            combo.current(0)
            combo.pack(side=tk.LEFT, padx=6)

            txt = tk.Text(
                win, wrap=tk.WORD, bg=self.c["input_bg"], fg=self.c["fg"],
                font=("Georgia", 12), padx=24, pady=18, relief=tk.FLAT
            )
            scroll = ttk.Scrollbar(win, command=txt.yview)
            txt.configure(yscrollcommand=scroll.set)
            txt.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
            scroll.pack(side=tk.RIGHT, fill=tk.Y)

            def show_chapter(i: int) -> None:
                i = max(0, min(i, len(chapters) - 1))
                idx_var.set(i)
                combo.current(i)
                txt.tag_configure("hl", background="#FEF08A", foreground="#0F172A")
                full_ch = f"{chapters[i][0]}\n{'=' * 40}\n\n{chapters[i][1]}"
                txt.configure(state=tk.NORMAL)
                txt.delete("1.0", tk.END)
                txt.insert("1.0", full_ch)
                if highlight_query:
                    spans = _find_highlight_spans(full_ch, highlight_query)
                    for s_i, e_i in spans:
                        txt.tag_add("hl", f"1.0+{s_i}c", f"1.0+{e_i}c")
                    if spans:
                        txt.see(f"1.0+{spans[0][0]}c")
                txt.configure(state=tk.DISABLED)

            tk.Button(
                top, text="◀ Önceki", command=lambda: show_chapter(idx_var.get() - 1),
                bg=self.c["card"], fg=self.c["fg"], relief=tk.FLAT, padx=10
            ).pack(side=tk.LEFT, padx=4)
            tk.Button(
                top, text="Sonraki ▶", command=lambda: show_chapter(idx_var.get() + 1),
                bg=self.c["card"], fg=self.c["fg"], relief=tk.FLAT, padx=10
            ).pack(side=tk.LEFT, padx=4)
            combo.bind("<<ComboboxSelected>>", lambda e: show_chapter(combo.current()))
            show_chapter(start_index)

        def _open_pdf_reader(self, win: tk.Toplevel, fpath: Path, start_index: int = 0, highlight_query: str = "") -> None:
            _ensure_pdf_backends()
            top = tk.Frame(win, bg=self.c["panel"], padx=10, pady=8)
            top.pack(fill=tk.X)

            page_var = tk.IntVar(value=0)
            info_lbl = tk.Label(top, text="", bg=self.c["panel"], fg=self.c["fg"])
            info_lbl.pack(side=tk.RIGHT, padx=10)

            can_render_img = HAS_PIL and HAS_IMAGETK and (HAS_FITZ or HAS_PDFIUM)
            total_pages = self.selected_book.pages if self.selected_book else 1
            if total_pages <= 0:
                _, total_pages = extract_pdf_page_text(fpath, 0)
            total_pages = max(total_pages, 1)

            if can_render_img:
                canvas = tk.Canvas(win, bg=self.c["bg"], highlightthickness=0)
                scroll = ttk.Scrollbar(win, orient=tk.VERTICAL, command=canvas.yview)
                canvas.configure(yscrollcommand=scroll.set)
                canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
                scroll.pack(side=tk.RIGHT, fill=tk.Y)

                def _pdf_wheel(ev: Any) -> str:
                    d = int(-1 * (ev.delta / 120))
                    if d == 0:
                        d = -1 if ev.delta > 0 else 1
                    canvas.yview_scroll(d, "units")
                    return "break"

                canvas.bind("<MouseWheel>", _pdf_wheel)
                win.bind("<MouseWheel>", _pdf_wheel)

                def show_page(i: int) -> None:
                    i = max(0, min(i, total_pages - 1))
                    page_var.set(i)
                    img = render_pdf_page_image(fpath, i, scale=1.25, highlight_query=highlight_query)
                    if img:
                        photo = ImageTk.PhotoImage(img)
                        canvas.delete("all")
                        canvas.create_image(20, 20, anchor="nw", image=photo)
                        canvas.image = photo  # type: ignore[attr-defined]
                        canvas.configure(scrollregion=(0, 0, img.width + 40, img.height + 40))
                    info_lbl.configure(text=f"Sayfa {i + 1} / {total_pages}")
            else:
                txt = tk.Text(
                    win, wrap=tk.WORD, bg=self.c["input_bg"], fg=self.c["fg"],
                    font=("Segoe UI", 11), padx=20, pady=16, relief=tk.FLAT
                )
                txt.pack(fill=tk.BOTH, expand=True)

                def show_page(i: int) -> None:
                    i = max(0, min(i, total_pages - 1))
                    page_var.set(i)
                    content, total = extract_pdf_page_text(fpath, i)
                    txt.tag_configure("hl", background="#FEF08A", foreground="#0F172A")
                    display_txt = content or "(Bu sayfada çıkarılabilir metin yok; görsel önizleme için PyMuPDF + Pillow kurun.)"
                    txt.configure(state=tk.NORMAL)
                    txt.delete("1.0", tk.END)
                    txt.insert("1.0", display_txt)
                    if highlight_query and content:
                        spans = _find_highlight_spans(display_txt, highlight_query)
                        for s_i, e_i in spans:
                            txt.tag_add("hl", f"1.0+{s_i}c", f"1.0+{e_i}c")
                        if spans:
                            txt.see(f"1.0+{spans[0][0]}c")
                    txt.configure(state=tk.DISABLED)
                    info_lbl.configure(text=f"Sayfa {i + 1} / {max(total, 1)}")

            tk.Button(
                top, text="◀ Önceki Sayfa", command=lambda: show_page(page_var.get() - 1),
                bg=self.c["card"], fg=self.c["fg"], relief=tk.FLAT, padx=10
            ).pack(side=tk.LEFT, padx=4)
            tk.Button(
                top, text="Sonraki Sayfa ▶", command=lambda: show_page(page_var.get() + 1),
                bg=self.c["card"], fg=self.c["fg"], relief=tk.FLAT, padx=10
            ).pack(side=tk.LEFT, padx=4)
            win.bind("<Left>", lambda e: show_page(page_var.get() - 1))
            win.bind("<Right>", lambda e: show_page(page_var.get() + 1))
            show_page(start_index)

    app = BisEbookApp(db)
    app.mainloop()


# =============================================================================
# Komut Satırı Arayüzü (CLI) ve Giriş Noktası
# =============================================================================

def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=f"{APP_NAME} (PDF & EPUB)")
    parser.add_argument("--db", type=Path, default=None, help="SQLite veritabanı yolu")
    parser.add_argument("--scan", type=Path, help="Belirtilen klasörü tara ve kitapları ekle")
    parser.add_argument("--list", action="store_true", help="Kütüphanedeki kitapları terminalde listele")
    parser.add_argument("--search", type=str, default="", help="Arama metni (--list ile)")
    parser.add_argument("--export", type=Path, help="Kütüphaneyi CSV veya JSON olarak dışa aktar")
    args = parser.parse_args(argv)

    db_path = args.db if args.db is not None else load_saved_db_path()
    db = LibraryDB(db_path)
    cli_mode = bool(args.scan or args.list or args.export)

    if args.scan:
        scanner = LibraryScanner(db, MetadataExtractor(covers_dir=covers_dir_for_db(db_path)))
        res = scanner.scan_directory(args.scan)
        print(
            f"Tarama tamamlandı -> Toplam: {res['total']}, "
            f"Yeni: {res['added']}, Mevcut: {res['skipped']}, Hata: {res['errors']}"
        )

    if args.list:
        books = db.list_books(search=args.search)
        if not books:
            print("Kütüphanede eşleşen kitap bulunamadı.")
        else:
            for b in books:
                print(
                    f"[{b.id}] ({b.fmt}) {b.title} — {b.author} | "
                    f"{b.pages} syf | {format_size(b.file_size)} | Durum: {b.status}"
                )

    if args.export:
        count = (
            db.export_json(args.export)
            if args.export.suffix.lower() == ".json"
            else db.export_csv(args.export)
        )
        print(f"{count} kitap dışa aktarıldı: {args.export}")

    if not cli_mode:
        launch_gui(db)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())