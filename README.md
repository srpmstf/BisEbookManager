Bis Ebook Manager
PDF ve EPUB e-kitaplarınızı klasörlerden otomatik tarayıp kütüphanenizde düzenleyebileceğiniz, masaüstü tabanlı bir e-kitap yöneticisi.
English: README.en.md
Özellikler
Klasörleri tarayarak PDF ve EPUB dosyalarını otomatik ekleme
Kitap meta verilerini ve kapaklarını otomatik çıkarma
Kategori (alt kategori destekli), etiket, puan ve okuma durumu yönetimi
Favori kitaplar ve kişisel notlar
Kitap kapağı rafı ve ayrıntılı liste görünümleri
Tam metin arama ve kitap içi arama
Dahili okuyucu (PDF ve EPUB) ve varsayılan uygulamayla açma
APA 7 kaynakça ve metin içi atıf üretimi
CSV ve JSON ile dışa ve içe aktarma
Koyu / açık tema ve Türkçe / İngilizce arayüz
Komut satırı desteği (--scan, --list, --export)
Kurulum
Python 3.10 veya üzeri gereklidir.
pip install -r requirements.txt

Çalıştırma
Arayüzle başlatmak için:
python bis_ebook_manager_v1.0.0.38.py

Komut satırından kullanmak için:
python bis_ebook_manager_v1.0.0.38.py --scan "C:\Kitaplar" --list
python bis_ebook_manager_v1.0.0.38.py --export kutuphane.csv

Veri Konumu
Kütüphane veritabanı (library.db), kapaklar ve ayarlar Windows'ta %APPDATA%\BisEbookManager klasöründe tutulur. Program bu dosyaları kurulum klasörüne yazmaz.
Bağımlılıklar
Pillow: Kapak görselleri için (HPND lisansı)
PyMuPDF: PDF okuma ve kapak çıkarma (AGPL-3.0)
pypdf: PDF meta verisi için yedek (BSD)
PyMuPDF AGPL-3.0 lisanslıdır; bu programın GPL-3.0 ile dağıtılması bu koşullarla uyumludur.
Güncelleme Sunucusu ve Gizlilik
Program açılışta yalnızca yeni sürüm ve duyuruları denetlemek için UPDATE_VERSION_URL (https://www.mustafasarp.com.tr/bisebookmanager/version.json) adresine salt okunur bir istek gönderir. Kişisel kullanıcı verisi, kütüphane içeriği veya telemetri toplamaz ve dışarı aktarmaz. Kendi sürümünüzü dağıtırsanız bu adresi kendi sunucunuzla değiştirin.
Kod İmzalama Politikası
Ücretsiz kod imzalama SignPath.io tarafından, sertifika ise SignPath Foundation tarafından sağlanmaktadır.
Derleme ve İmzalama Süreci: Resmi Windows sürümleri doğrudan bu herkese açık GitHub deposundan GitHub Actions ile derlenir. Her sürümün imzalanması yayımlanmadan önce manuel onay gerektirir.
Geliştiriciler ve İnceleyiciler (Committers & Reviewers): Mustafa Sarp (@srpmstf)
İmza Onaylayıcıları (Approvers): Mustafa Sarp (@srpmstf)
Lisans
Bu program GNU Genel Kamu Lisansı v3 (GPL-3.0) ile lisanslanmıştır. Programı özgürce kullanabilir, inceleyebilir, değiştirebilir ve dağıtabilirsiniz; ancak dağıttığınız türevler de aynı lisansla ve kaynak kodu ile birlikte dağıtılmalıdır.
