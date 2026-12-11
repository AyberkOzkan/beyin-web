# Değişiklikler

## 0.4.0 (2026-12-12)

- Ayarlar'daki “Ajan köprüleri” penceresinden Claude Code ve Codex için Beyin köprüsü kurulup kaldırılabiliyor: proje klasörleri seçilir, ajanın ayar dosyasına ne yazılacağı önce gösterilir, onaylanınca yazılır ve dosyanın yedeği alınır. beyin-web WSL'de çalışırken Windows'taki ajanlara da köprü kurar; bu köprü WSL kapalıyken WSL'i başlatmaz.

- Hafıza dosyaları (Last-Session ve Threads) sınırı aşınca üst çubukta uyarı çıkıyor; ajan oturumu hangi klasörde açılırsa açılsın görünür. Hafıza'daki yeni “Sınır” bölümünden Beyin'in kendi sıkıştırması önce önizlenir, onaylanınca çalışır: eski girdiler özel arşive kelimesi kelimesine taşınır, hiçbir şey silinmez. Taşınacak eski girdi yoksa ajana verilecek kısaltma talimatı kopyalanabilir.

- Yedekler parolayla kilitlenebiliyor: “Şimdi yedek al” penceresinde “Parolayla kilitle” seçilince yedek AES-256 ile şifrelenir, parola hiçbir yere kaydedilmez. Kilitli yedek başka bir bilgisayarda beyin-web'e yüklenip parolayla açılabilir. Aynı pencerede gizli notları yedeğe katmama seçeneği de var. Parolalı yedek için isteğe bağlı `cryptography` kütüphanesi gerekir.

- Yedekler indirilebiliyor: yedek listesinde her yedeğin yanında bir indirme düğmesi var; indirmeden önce yedeğin gizli notları da içerdiği hatırlatılıyor. Yedek klasörü bir bulut eşitleme klasöründeyse (Dropbox, Google Drive ve benzerleri) uyarı gösteriliyor. Linux'ta yedek klasörü yalnızca kullanıcıya açık olarak oluşturuluyor.

- Yeni logo: karakalem beyin artık çizgili bir defter sayfasında; masaüstü kısayolu, uygulama penceresi ve yan menü aynı çizimi gösteriyor. Yan menüde logonun altında Beyin'in değil beyin-web'in sürümü yazıyor.

- Geliştirme tarafında JS, CSS ve HTML statik denetimi (ESLint, Stylelint, html-validate) CI'da koşuyor; uygulamanın kendisine bağımlılık eklenmedi.

## 0.3.0 (2026-12-03)

- Düzeltme: Tablo içindeki takma adlı bağlantılar (Obsidian'ın tabloda yazdığı `[[Not\|takma ad]]` biçimi) kırık sayılıyordu; hedef artık doğru okunuyor, bağlantı not sayfasında, geri bağlantılarda ve Grafik'te çalışıyor.

- Düzeltme: Ana Sayfa açılırken içerik gelince aşağı kayıyordu (gerçek bir vault'ta yaklaşık 100 piksel); kartlar artık yüklenirken dolu yüksekliklerini ayırıyor. Raporlar, Hedefler, Günlükler ve Projeler de yüklenirken yerinden oynamıyor; Günlükler'de oturum kartları artık zaman çizgisinin altında.

- Sunucu kapanınca yeniden açma adımlarını gösteren bağlantı ekranı eklendi; aynı oturum geri gelirse sayfa kendiliğinden devam eder. Ekran, sunucu kapalıyken sayfa yenilendiğinde de açılır.

- Testler türlerine göre klasörlere ayrıldı; `scripts/check.py` (quick / full / release) her platformda tek giriş, kapsam raporu veriyor; GitHub Actions Linux'ta üç Python sürümüyle, Windows'ta Edge'deki tarayıcı testleriyle koşuyor.

- Düzeltme: sunucu meşgulken (büyük bir vault taranırken) açılan sayfa bazı stil ve betik dosyalarını yükleyemeyip yarım açılabiliyordu; Windows, aynı anda gelen bağlantıların bir kısmını reddediyordu. Bekleyen bağlantı kuyruğu büyütüldü.

- Uygulama penceresinde beyin-web'in kendi simgesi görünüyor. Üst çubuk sayfa kayarken yerinde kalıyor; aşağı inince sağ altta “Başa dön” düğmesi çıkıyor. En fazla beş yedek tutuluyor: dolunca yeni yedek alınmıyor, her yedeğin yanında onay isteyen bir silme düğmesi var; en az iki yedek korunur. Başka bir bilgisayarda alınan yedek “Yedek yükle” ile bu makineye alınabiliyor.

- Kısayol beyin-web'i adres çubuğu ve sekmesi olmayan ayrı bir pencerede açıyor (Edge, Chrome ya da Brave; yoksa varsayılan tarayıcı). Pencere kapanınca sunucu da kısa süre içinde kapanıyor. Eski davranış için `config.json`'da `"app_window": false` ya da `--browser-tab`.

- Arayüz: üst çubuktaki kutu artık her şeye tek giriş (tıkla, `Ctrl K` ya da `/`); kısayol kutunun üstünde yazıyor. Yan menüdeki yedek seçicisi yazılı “Yedekler” düğmesiyle açılıyor. Grafik süzgeçleri aynı hizada. Kenar karalamaları sayfa içinde gezinirken yer değiştirmiyor.

- Güvenlik: aynı makinede başka bir porttaki program beyin-web'in oturum çerezini alsa bile API'yi çağıramıyor (API artık yalnızca giriş bağlantısıyla gelen ikinci bir anahtarı kabul ediyor); kapanmış bir beyin-web'in portuna oturan başka bir program, açık sunucu sanılıp oturum bilgisini ve giriş belirtecini alamıyor.

- Sağlamlık: yedekte aynı ada düşen ya da Windows aygıt adı taşıyan dosyalar reddediliyor; Linux ve macOS'ta açılan yedek yalnızca kullanıcıya açık; sunucu yavaş ya da çok sayıda bağlantıya karşı sınırlı; 4 MB'tan büyük notlar okunmuyor; Linux ve macOS'ta vault'a yazma ve okuma üst klasör sembolik bağlarıyla dışarı kaçamıyor.

- Güvenlik düzeltmeleri: tuhaf adlı bir yedek artık uygulama verisini silemiyor; özeti gizlenen receipt Beyin aramasında da metin taşımıyor; kaçış içeren tırnaklı `visibility` anahtarı gizliliği aşmıyor; geri yüklenen yedekteki Beyin kodu onay verilene kadar çalıştırılmıyor; Windows başlatıcısı çalışma klasöründeki programları çalıştırmıyor; büyük/küçük harf çakışması gizli kaynağı saklamıyor; kapanmayan `[[` dizisi taramayı yavaşlatmıyor.

- Kaynak dosyalara SPDX lisans ve telif başlıkları, depoya köken notu (`NOTICE`) eklendi.

- İlk kurulumda bulunan yedekleri görüntüleme veya mevcut dosyalara dokunmadan yeni bir vault olarak geri yükleme penceresi eklendi.

- Sağlık penceresine Beyin'in olay, gizlilik, görev, model çağrısı, gözden geçirme, bilgi tazeliği ve git yedeği denetimleri eklendi.
- Gizli kaynakları anan receipt'ler artık kaynak sayısıyla gösteriliyor; özetleri ve gizli kaynak referansları zincir boyunca ayıklanıyor.
- Yan menüde vault ve yedek seçici ile “Şimdi yedek al” düğmesi eklendi; yedek görünümü sarı salt okunur şerit ve zeminle ayırt edilir, ana vault'a tek tıkla dönülür.
- `supersedes` ilişkileri güven, döngü ve tarih kurallarıyla çözülür; eskiyen kayıtlar listelerde ve okuyucuda etiketlenir, eşit arama skorunda geriye alınır.
- Katı tamamlama sözleşmesi olan görevler “Katı” rozetiyle gösterilir; kanıt alanı olmayan tamamlanmış görevlerde “Katı · kanıt yok” ipucu yer alır.
- Bir yedek salt okunur açılabiliyor: ZIP özetiyle doğrulanıyor, güvenle çıkarılıyor ve ayrı bir beyin-web sunucusunda Beyin'siz, yazmasız gösteriliyor (`POST /api/v1/backups/<id>/open`); boşta 30 dakikada kendisi kapanıyor.
- Sağlamlık düzeltmeleri: `--reuse` salt okunur ve yazılabilir sunucuyu karıştırmıyor; hedef güncellemesi dosya izinlerini koruyor; sunucu yeniden başlayınca eski önbellek etiketi kullanılmıyor; hafıza klasörü mutlak yol olarak gelince de tanınıyor; sayfa gece yarısı ve gün dönümünde yenileniyor; eşzamanlı ilk başlatmada belirteç boş kalmıyor; Windows başlatıcısı Python 3.11'den eskisini seçmiyor.
- Gizlilik denetimi tırnaklı anahtarlar, kapanmamış ön bilgi, eşdeğer receipt yolları ve sağlık yanıtındaki hafıza dosyaları için sıkılaştırıldı; geçersiz tarihli oturum kartları artık günlükleri bozmuyor.
- Ctrl+K (Mac’te Meta+K) ile sayfa, proje ve kayıtlara hızlı geçiş eklendi; üst çubuk aramasının kısayolu `/` oldu.
- Beyin sürümü değişince üst çubukta kapatılabilir bir uyarı gösterilir ve açık sayfa yeniden okunur.
- Arama kutusu yazarken duraklayınca baştan kurulmuyor; imleç yerinde kalıyor.
- Hafıza sayfasına oturum ve arşiv kararlarını birleştiren, proje ve metinle süzülebilen salt okunur Kararlar sekmesi eklendi.
- Ana Sayfa, son bakıştan beri değişip o penceredeki hiçbir receipt'te anılmayan notları özet satırında ve “Habersiz değişenler” sütununda gösterir.
- İngilizce adres takma adları eklendi; uygulamanın kendi bağlantıları Türkçe kalır.
- Yedek: `--backup` vault'un tarihli bir ZIP'ini ve SHA-256 özetini yedek klasörüne yazar (varsayılan vault'un yanındaki `Beyin-yedekler`); `GET`/`POST /api/v1/backups` listeler ve yedek alır. Vault'a yazılmaz, `--read-only`'de de çalışır.
- Başlatıcıların Python bulunamadı mesajı Türkçe ve İngilizce iki satır oldu; `--help` çıktısında `--idle-exit` için `MINUTES` kullanılıyor ve kurulum rehberine altı adımlı İngilizce bölüm eklendi.
- Yerel arama sözcük başından eşleşir, tırnakla tam ifade arar ve Türkçe harflerle tam eşleşenleri öne alır; `ısı → projesi` yanlış eşleşmesi düzeltildi. `cinar → Çınar` ve `api → API` katlaması korunur.
- Proje ve görev sayfalarına **Ajana ver** düğmesi eklendi: mevcut durum ve kaynak yolları sohbete yapıştırılacak kısa bir Markdown blok olarak kopyalanır; vault'a ya da sunucuya yazılmaz.
- Gizlilik Beyin'le aynı kurala getirildi: `visibility: private` notların yanı sıra hassas klasörlerdeki notlar da okunmadan gizlenir; hassas klasördeki veya `private` bir kaynağa bağlı receipt'ler de artık gizlenir ve gizli sayısına eklenir. Güvenilmez rozeti `trust: untrusted`, `trusted: false` ve `status: untrusted` kayıtlarında da görünür; bu kayıtlar gizlenmez.
- Ana Sayfa'ya son bakıştan beri gelen işleri ve değişen notlarla görevleri özetleyen satır ve açılabilir listeler eklendi; son bakış zamanı yalnızca tarayıcıda tutulur, vault'a ve Beyin'in durum klasörüne yazılmaz.

## 0.2.2 (2026-10-18)

- Boşta kapanma (`--idle-exit`, kısayolda 30 dakika) artık arayüzün kullanılmadığı süreyi sayar: açık bir sekmenin 5 saniyede bir yaptığı yoklama ve vault değişince kendini yenilemesi süreyi uzatmaz; fare, dokunma, tekerlek, kaydırma ya da klavye uzatır. 0.2.1'de görünür bir sekme sunucuyu sürekli açık tutuyordu.

## 0.2.1 (2026-10-17)

- Giriş çerezi artık geçici bir oturum değeri taşır; yeniden açma çalışan arayüzü kilit dosyasından bulur ve kalıcı belirteci başka portlara göndermez.
- Giriş belirteci bir kez yenilenir: 0.2.0'ın `token` dosyası ve kalıcı belirteci taşıyan 30 günlük çerezi ilk açılışta silinir, belirteç artık `login-token` dosyasında durur.
- Hedefler, yalnızca `goals/` altındaki hedef ve alışkanlıkları değiştirebilir; diğer klasörlerdeki notlar görünmeye devam eder.
- Ajan kurulum rehberinde (`beyin-web.md`) kendiliğinden kapanmanın sekmeler kapandıktan ya da tarayıcı arka plana alındıktan sonra işlediği açıklandı.
- Beyin başlatıcısı indirmeleri resmî HTTPS adresleri ve üç yönlendirmeyle sınırlar; durum denetimi kurulu kodu çalıştırmaz.

Güvenlik incelemesi ve önerileri için bakımcıya teşekkürler.

## 0.2.0 (2026-10-13)

Yeni sayfalar ve dil:

- **Hedefler sayfası.** Uzun vadeli hedefler, yıl hedefleri, yılın teması, odak alanları ve alışkanlık takibi. Arayüzün vault'a yazan tek sayfasıdır: hedef ve alışkanlık eklenir, adımlar ve günler işaretlenir, silinen not vault'un `.trash` klasörüne taşınır ve sayfadaki Çöp Kutusu'ndan geri alınır. `--read-only` yazmayı kapatır.
- **Raporlar sayfası.** Haftalık özet, son 30 gün, proje ilerlemeleri, bilgi birikimi ve haftanın öğrenilenleri; yalnızca vault'taki kayıtlardan hesaplanır.
- **İngilizce arayüz.** Dil, Ayarlar'dan seçilir; `--lang en` ya da `config.json`'da `"language": "en"` varsayılanı değiştirir. Tarih, sayı ve çoğul biçimleri dile uyar.

Kurulum ve kullanım:

- **Tek komutla kurulum.** `--install` arayüzün bir kopyasını kullanıcı klasörüne alır, vault yolunu ayarlara yazar ve bir kısayol bırakır (Windows'ta Başlat menüsü ve masaüstü, Linux'ta uygulama menüsü, macOS'ta masaüstü; WSL'de Windows kısayolu). Sonrası çift tık; vault'a dosya konmaz. `--uninstall` geri alır.
- **Koyu imleç.** Açık zeminde kaybolan beyaz imlecin yerine arayüzde koyu bir imleç kullanılır; Ayarlar'dan sistemin imlecine dönülebilir.
- **Ayarlar çekmecesi.** Dişli düğmesi artık çalışıyor: dil seçimi (üst çubukta ayrı bir dil düğmesi yoktur), imleç seçimi, Beyin'in Yakala, tercihler ve güncelleme rehberlerine bağlantılar ve **Arayüzü kapat**.
- İkinci kez başlatılan arayüz yeni sunucu açmaz, çalışanı gösterir (`--reuse`).
- Yeni kurulmuş, henüz güncelleme denetimi yapmamış bir Beyin'de üst köşede "Yalın kip" yazıyordu; sürüm artık vault'taki `.beyin-version`'dan okunuyor.
- README'nin başındaki ekran görüntüsünün yerine arayüzü gezen kısa bir GIF kondu (uydurma kişi ve projeler).
- **Asistana kurdurma.** `beyin-web.md`, Beyin'in `beyin.md`'si gibi bir ajan kurulum rehberidir: asistana verilince Python'u bulur, depoyu indirir, kurar ve vault'a dokunulmadığını denetler.
- Linux ve macOS başlatıcısı 3.11'den eski bir `python3`'ü atlar, `python3.11` gibi sürümlü adları kendisi bulur (Ubuntu 22.04'te `python3` 3.10'dur). Windows'ta çıktı bir programa aktarılırken Türkçe harfte çöken komut satırı düzeltildi.
- **Kısayol simgesi.** Kısayol kâğıt zemin üstünde karakalem bir beyinle görünür; küçük boylar için ayrıca, daha kalın çizilmiş bir sürüm vardır. Yan menüdeki adın yanında da aynı beyin durur.
- **Ad.** Arayüz kendini "Beyin" diye adlandırır; vault'un klasör adı yan menünün altında görünmeye devam eder.
- **Beyin için başlatıcı (önizleme).** `upstream/beyin_v3_web.py`, `yakala` düzeninde `kur | ac | durum | kaldir`; `scripts/build_release.py` her makinede aynı sürüm paketini ve SHA-256 özetini üretir.

Çizimler:

- **Kenar karalamaları.** Kâğıdın kenarına çiziktirilmiş gibi 16 küçük karalama, sayfanın boş kalan yerlerinde belirir; içeriğin üstüne gelmez, tıklamayı engellemez.
- **31 karakalem çizim.** Ana Sayfa karşılamasında, yan menünün altında, sayfa başlıklarında, "Bilgi Kasam" kartında ve boş kutularda; her yer kendi çizimlerinden birini rastgele gösterir. Çizimler kutu içinde küçük resimler değil, sayfanın parçasıdır: karşılamadaki çizim satırından taşar, karttaki çizim sayaçların altına uzanır, yan menüdeki çizim kenardan kenara yayılır. Kendi çiziminizi `static/img/` altına yuvanın adıyla koyabilirsiniz.

Var olan sayfalar:

- Günlükler'e "Seçili Gün Özeti" ve "Yaklaşanlar" kutuları eklendi.
- Grafik koyu bir gökyüzü sahnesinde çiziliyor; düğümler yavaşça süzülüyor, üzerine gelinen notun bağlantıları öne çıkıyor.
- Hafıza bir seferde tek bölüm gösteriyor; kurallar tek satır, içlerinde arama var.
- Üst çubuğa "Obsidian'da Aç" düğmesi geldi; açık olan notu ya da vault'u Obsidian'da açar.
- İşlem kayıtları (receipt) özetlerinden çıkarılan başlıklarla gösteriliyor.
- Yerleşim sıkılaştırıldı: Ana Sayfa 1672 × 941 pencerede kaydırmadan görünüyor.
- İkincil metin ve bağlantı renkleri koyulaştırıldı (karşıtlık en az 4,5:1).
- Sayfa içi süzme kutuları üst çubuktaki aramayla aynı davranıyor: "api" "API"yi, "cinar" "Çınar"ı buluyor.

Hız:

- 2.000 notluk vault'ta ilk tarama WSL'de (`/mnt/c`) 31,3 saniyeden 0,54 saniyeye indi.

## 0.1.0 (2026-10-11)

İlk sürüm: Ana Sayfa, Projeler, Bilgi, Günlükler, Grafik, Arama ve Hafıza sayfaları; sağlık çekmecesi; klavye ve ekran okuyucu desteği; Linux, macOS ve Windows başlatıcıları. Salt okunur.
