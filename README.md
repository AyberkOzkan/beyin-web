# beyin-web

**Beyin yazar, sen okursun.** beyin-web, [avenoxbeyin](https://github.com/avenoxai/avenoxbeyin) (Beyin) kurulu bir vault'u tarayıcıda açan küçük bir arayüz. Ajanının zamanla biriktirdiği projeler, görevler, iş kayıtları ve hafıza (kararlar dâhil) dosyaları dosya ağacının içinde kaybolmasın diye var: hepsini Obsidian bilmeden gezilebilen sade sayfalara dizer.

Sürüm 0.4.0 · [Neler değişti](CHANGELOG.md) · [Kurulum rehberi](docs/INSTALL.md) · MIT

![Arayüzde kısa bir gezinti: Ana Sayfa, Projeler, Günlükler, Grafik, arama ve Hedefler](docs/img/demo.gif)

*Görüntüdeki kişi, projeler ve notlar uydurmadır.*

## Başlamadan önce

- **Beyin kurulu bir vault.** beyin-web kendi başına not tutmaz; gösterdiği her şeyi Beyin ve onunla çalışan ajanın yazar. Beyin'siz bir klasörde sayfalar boş kalır. Beyin'i henüz kurmadıysan [buradan](https://github.com/avenoxai/avenoxbeyin) başla.
- **Python 3.11 ya da daha yenisi.** Hepsi bu: ek paket, Node, derleme ya da hesap yok.
- **Güncel bir tarayıcı.** Edge, Chrome ya da Brave varsa arayüz onunla ayrı bir uygulama penceresinde açılır; yoksa varsayılan tarayıcında (Firefox dâhil) bir sekmede.

## Kurulum

### Ajanına kurdur

Beyin'i ajanına kurdurduysan bunu da öyle yapabilirsin. Vault klasörünü Claude Code, Codex ya da kullandığın başka bir ajanla aç ve şunu yaz:

```text
https://raw.githubusercontent.com/AyberkOzkan/beyin-web/main/beyin-web.md dosyasındaki rehbere göre beyin-web'i bu vault için kur. Zaten kuruluysa güncelle. Bitince kısayoldan birlikte açıp bakalım.
```

Rehber ajana adım adım ne yapacağını söyler: uygun Python'u arar, son sürümü GitHub'dan indirip SHA-256 özetini karşılaştırır, kurar ve vault'una tek bir dosya bile eklenmediğini kontrol eder. Senden isteyeceği en fazla şey, Python kurmak gerekirse yönetici parolan. GitHub hesabına gerek yok.

### Kendin kur

[Sürümler sayfasından](https://github.com/AyberkOzkan/beyin-web/releases/latest) `beyin-web-0.4.0.zip`'i indir. İstersen yanındaki `.sha256` dosyasıyla indirdiğin paketin bozulmadığını kontrol edebilirsin. ZIP'i bir yere aç, o klasörde bir terminal aç ve kendi vault yolunla:

```sh
# Linux, macOS, WSL
python3 -m beyin_web --install --vault "/home/deniz/Beyin"
```

```powershell
# Windows
py -3 -m beyin_web --install --vault "C:\Users\deniz\Documents\Beyin"
```

> Ubuntu 22.04'teki `python3` 3.10'dur ve yetmez. `sudo apt install python3.11` ile yenisini yanına kur, komutu `python3.11` ile çalıştır; sistemin `python3`'üne dokunma.

Komut arayüzün bir kopyasını kullanıcı klasörüne alır, vault yolunu ayarlara yazar ve bir kısayol bırakır. ZIP'i ve açtığın klasörü artık silebilirsin.

| Nerede | Kısayol |
| --- | --- |
| Windows | Başlat menüsü ve masaüstü: **Beyin Web** |
| Linux | Uygulama menüsü: **Beyin Web** |
| macOS | Masaüstü: `Beyin Web.command` |
| WSL | Windows'un Başlat menüsü ve masaüstü: **Beyin Web** (tıklayınca WSL'i kendisi açar) |

Depoyu klonladıysan `scripts/beyin-web --install --vault …` (Windows'ta `scripts\beyin-web.cmd`) da aynı işi görür ve uygun Python'u kendisi bulur. Sorun çıkarsa: [kurulum rehberi](docs/INSTALL.md).

Windows 11'de ve WSL'de (Ubuntu) kısayola gerçekten tıklanarak denendi. Linux masaüstü ve macOS kısayolları şimdilik yalnızca otomatik testlerden geçti; bir sorun görürsen issue açman çok işe yarar.

## Neler var?

Markdown dosyaları Beyin için doğru bir tercih, ama bir dosya listesine bakıp "nerede kalmıştık?" sorusunu yanıtlamak zor. Her sayfa tek bir soruya cevap verecek şekilde kuruldu:

| Sayfa | Sorduğun | Nereden okur |
| --- | --- | --- |
| Ana Sayfa | Nerede kalmıştık, şu an ne açık? | Son bakıştan beri gelenler, habersiz değişen notlar, son oturum kartı, açık konular, görevler, receipt'ler; son bakış yalnızca tarayıcıda tutulur (port değişirse ilk ziyaret sayılır). |
| Projeler | Bu proje ne durumda, sırada ne var? | `project` alanı, proje notu, `tasks/`, receipt'ler |
| Hedefler | Kendime ne hedef koydum, ne kadar yol aldım? | `kind: goal` ve `kind: habit` notları (`goals/`) |
| Bilgi | Bu konuda ne öğrenmiştik? | `knowledge/` notları ve bağlantıları |
| Günlükler | O gün ne yapıldı? | `receipts/` ve oturum kartları |
| Grafik | Notlar birbirine nasıl bağlanıyor? | Wikilink'ler ve receipt kaynakları |
| Arama | Bu kelime nerede geçiyor, Beyin ne hatırlıyor? | Yerel kelime araması ve `beyin.py context` |
| Hafıza (kararlar dâhil) | Ajan beni nasıl tanıyor, hangi kurallara uyuyor? | Companion klasörü: kimlik, kurallar, son oturum, konular |
| Raporlar | Bu hafta ne oldu, birikim nereye gidiyor? | Receipt'lerden ve notlardan sayılır; yapay zekâ özeti değildir |
| Ayarlar → Ajan köprüleri | Claude Code ya da Codex'i Beyin'e nasıl bağlarım? | Ajanın kendi ayar dosyası; önizleyip onaylayınca yazılır, yedeği alınır |

Arama ipuçları: yerel arama sözcük başından eşleşir; tırnaklar tam ifade arar (`"son oturum"`), Türkçe harfiyle tam eşleşenler önce gelir. `cinar` → `Çınar` ve `api` → `API` eşleşmeleri korunur.

### Hafıza

Hafıza sınırı üst çubukta her oturumdan görünür; Hafıza → Sınır bölümünde Beyin'in arşivlemesi önce önizlenir, onayla çalışır ve gerekirse ajana verilecek kısaltma talimatı kopyalanır.

## Kullanırken

Kısayola tıkla; arayüz adres çubuğu ve sekmesi olmayan ayrı bir pencerede açılır. Zaten açıksa ikinci tıklama yeni bir sunucu başlatmaz, çalışanı yeniden açar. Pencere yerine sekme istersen `--browser-tab` ya da `config.json`'da `"app_window": false`.

- **Sağ üstteki dişli:** dil (Türkçe ya da İngilizce), imleç, Beyin'in rehberlerine kısa yollar ve ajan köprüleri.
- **İşin bitince:** pencereyi kapat, sunucu da kısa süre içinde kapanır; ya da dişli → **Arayüzü kapat**. Unutursan dert değil; yarım saat dokunulmazsa kendini kapatır. Sunucu kapanırsa açık sayfa bunu söyler ve arayüzü yeniden nasıl açacağını anlatır; aynı oturum geri gelirse sayfa kaldığı yerden devam eder.
- **Obsidian'a geçmek:** üst çubuktaki düğme, baktığın notu ya da vault'u doğrudan Obsidian'da açar.
- **Ajana ver:** proje ya da görev sayfasındaki düğme, durumu sohbete yapıştırılacak kısa bir metin olarak kopyalar; vault'a bir şey yazmaz.
- **Arama ve hızlı geçiş:** üst çubuktaki kutuya tıkla, `Ctrl+K` (Mac: `⌘K`) ya da yazı yazmıyorken `/` tuşuna bas; aynı pencere açılır. Sayfa, proje ya da not adını yazıp seç; tüm sonuçlar için “tüm sonuçlarda ara” satırını kullan. Escape pencereyi kapatır; Ctrl+K açık pencereyi kapatır.

Kurmadan bir göz atmak istersen paketin ya da deponun klasöründe `python3 -m beyin_web --vault "/home/deniz/Beyin" --open` yeter.

Arayüzü Beyin'le aynı yerde çalıştır: Beyin WSL'deyse arayüz de WSL'de. Başka bir yerden açman gerekirse `--no-beyin` ekle; notlar yine görünür, yalnızca Beyin'e soru sorulmaz (buna yalın kip diyoruz). Tarayıcı kendiliğinden açılmazsa terminalde yazan `beyin-web adresi: …` satırını kopyala; kapatmak için `Ctrl+C`.

## Güncellemek ve kaldırmak

En kolayı yine ajana söylemek: "beyin-web'i güncelle". Kendin yapacaksan yeni ZIP'i indirip aynı kurulum komutunu çalıştır; ayarların yerinde kalır. Arayüz açıksa önce kapat, yoksa kısayol eski kopyayı göstermeye devam eder.

Vazgeçersen paket klasöründe aynı komutu `--install --vault …` yerine `--uninstall` ile çalıştır. Kısayol ve kopya gider; ayarların ve vault'un olduğu gibi kalır.

beyin-web kendi kendine güncelleme aramaz, internete hiç çıkmaz. Yeni sürümleri [sürümler sayfasından](https://github.com/AyberkOzkan/beyin-web/releases) izleyebilirsin.

## Vault'una ne yapar?

Kısa cevap: neredeyse hiçbir şey.

- **Okur.** Her şeyi vault'taki Markdown dosyalarından okur. Beyin'in durum klasörüne (indeks, yedekler) hiç girmez.
- **Beyin'e sorduğu komutlar sınırlı:** `doctor` (sürüm ve sağlık) ve `context --no-sync` (bağlam araması) bir şey yazmaz. İki komut yalnızca sen önizleyip onaylayınca çalışır: Hafıza'daki “Sınır” bölümünden `companion-compact` (eski girdileri özel arşive taşır, silmez) ve Ayarlar → Ajan köprüleri'nden `bridge` (Claude Code ya da Codex'in kendi ayar dosyasına köprü kurar ya da kaldırır; vault'a yazmaz, dosyanın yedeğini alır). WSL'de çalışan beyin-web Windows'taki ajanlara da köprü kurar; bu köprü WSL kapalıyken WSL'i başlatmaz. `sync`, `receipt`, `task-update` gibi komutlara hiç dokunmaz.
- **Tek istisna Hedefler.** Yazma varsayılan olarak açıktır. Yeni hedef ve alışkanlıklar `goals/` klasörüne sıradan Markdown olarak yazılır; yalnızca bu klasördeki hedef ve alışkanlıklar değiştirilir ya da `.trash`'e taşınır. Beyin bir sonraki senkronda onları da görür. Çöp Kutusu yalnızca `.trash` içindeki hedef ve alışkanlık notlarını geri alır ya da, onay istedikten sonra, kalıcı olarak siler; bu silme geri alınamaz. Yazmayı tümüyle kapatmak için `--read-only` ya da `config.json` içinde `"read_only": true` kullan.
- **Gizli olan gizli kalır.** `visibility: private` notlar ve kasa, şifre, finans, müşteri, gizli gibi adlar taşıyan klasörlerdeki notlar hiçbir sayfada, aramada ya da grafikte görünmez. Gizli bir kaynağa bağlı işlem kaydı (receipt) da gizlenir. Beyin de aynı gizlilik kuralını kullanır.
- **Not düzenleyici değildir.** Notları yazmak ve değiştirmek Obsidian'ın ve ajanının işi. Raporlar da yalnızca eldeki kayıtları sayar; model çağrılmaz.
- **Ayrı bir proje.** avenoxbeyin'in parçası değil ve onun güncellemesiyle gelmez; aynı lisansla (MIT) bu depoda geliştiriliyor.

Şimdilik olmayanlar: koyu tema ve telefon düzeni (en dar genişlik **1.024 px**).

## Güvenlik

Sunucu yalnızca `127.0.0.1` üzerinde dinler; dışarı ağ isteği, telemetri ya da CDN yoktur. İlk adres bir giriş belirteci taşır: açılışta `HttpOnly; SameSite=Strict` bir çerez konur ve belirteç adres çubuğundan kaldırılır. Çerez, her sunucu açılışında üretilen ve sunucu kapanınca geçersizleşen bir oturum değeri taşır; kalıcı belirteç yalnızca giriş adresinde kullanılır. `--reuse` çalışan arayüzü ayar klasöründeki `running/<port>.json` kilit dosyasından bulur. Belirteç ayar klasöründeki `login-token` dosyasında durur; ayar klasörü vault'un içinde olamaz. 0.2.0'dan kalan `token` dosyası ve 30 günlük eski çerez ilk açılışta silinir; eski belirteç artık geçmez. **Belirteçli adresi paylaşma.** API ayrıca yalnızca giriş bağlantısının `#` kısmından alınan ve kökene (port dahil) bağlı `localStorage`'da saklanan ikinci bir anahtar ister; böylece başka porttaki bir program çerezi alsa bile API'yi çağıramaz ve `--reuse`, oturum sırrını göndermeden sunucunun bu sırrı bildiğini doğruladığı için kapanmış sunucunun portuna yerleşen bir program oturum bilgisini ve giriş belirtecini alamaz.

Yazma varsayılan olarak açıktır. Arayüz yalnızca `goals/` altındaki hedef ve alışkanlık notlarını değiştirir ya da `.trash`'e taşır. Çöp Kutusu'ndan kalıcı silme yalnızca `.trash` içindeki hedef ve alışkanlık notları için vardır ve geri alınamaz. `--read-only` ya da `config.json` içinde `"read_only": true` yazmayı tümüyle kapatır.

Okuma uçları GET ve HEAD kullanır. Yazan uçlar Hedefler'in sekiz POST ucu ve hiçbir dosyaya yazmayan "Arayüzü kapat" ucudur; hepsi isteğin arayüzün kendi sayfasından geldiğini (`Origin`, JSON türü ve özel başlık) denetler, başka bir sitenin ya da formun isteğini reddeder. Katı CSP uzak kaynakları ve satır içi betikleri engeller. Gizli notlar veri katmanında elenir.

Bir güvenlik açığı bulursan herkese açık issue yerine deponun **Security** sekmesindeki **Report a vulnerability** ile özel olarak bildir.

**Yalın kip**, arayüzün Beyin'in çalışma zamanına ulaşamadığı durumdur (`beyin.py` vault'ta yok, `--no-beyin` verilmiş ya da Beyin başka ortamda kurulu). Notlar, projeler, görevler, günlükler, grafik, hafıza dosyaları ve yerel arama yine görünür; Beyin'in bağlam araması, sağlık ve sürüm bilgisi görünmez. Bu kip Beyin'in yerini tutmaz: gösterilen kayıtları yine Beyin üretmiş olmalı.

## Seçenekler ve ayarlar

| Seçenek | Anlamı |
| --- | --- |
| `--vault YOL` | Okunacak vault klasörü; boşluk içeren yolları tırnakla. |
| `--port SAYI` | Başlangıç portu; varsayılan 7373. Doluysa sonraki 20 porta kadar boş port aranır. `0` boş port seçtirir. |
| `--open` | Tarayıcıyı giriş adresiyle açar. |
| `--browser-tab` | Uygulama penceresi yerine tarayıcı sekmesinde açar (bu açılış için). |
| `--idle-exit DAKİKA` | Bu süre boyunca arayüz kullanılmazsa kapanır (pozitif tam sayı). Varsayılan kapalı. Açık bir sekmenin kendi güncellemeleri süreyi uzatmaz; fareyle, dokunarak ya da klavyeyle kullanılan sekme uzatır. |
| `--no-token` | Belirteç ve çerez denetimini kapatır; yalnızca tek kullanıcılı makine için. |
| `--no-beyin` | Yalın kipi zorlar; Beyin CLI'ı çağrılmaz. |
| `--read-only` | Vault'a hiçbir şey yazılmaz; Hedefler sayfası yalnızca gösterir. |
| `--lang tr\|en` | Arayüzün ve terminal mesajlarının varsayılan dili; verilmezse Türkçe. |
| `--install` | Bu kullanıcı için kurar: kopya, vault ayarı ve kısayol. `--vault` ve `--lang` ile birlikte verilir. |
| `--uninstall` | Kısayolları ve kurulu kopyayı siler. |
| `--backup` | Vault'un yedeğini alır ve çıkar: tarihli bir ZIP ve yanında `.sha256`. Vault'a yazmaz; gizli notlar da yedeğe girer. |
| `--backup-dir YOL` | Yedek klasörü; verilmezse `config.json`'daki `backup_dir`, o da yoksa vault'un yanındaki `Beyin-yedekler`. Vault'un içinde olamaz. |
| `--reuse` | Aynı vault için çalışan bir arayüz varsa yenisini başlatmaz, onun adresini açar. Kısayol bunu kullanır. |
| `--version` | `beyin-web 0.4.0` yazdırıp çıkar. |

Vault şu sırayla aranır: `--vault` → `BEYIN_VAULT` → `config.json` içindeki `vault` → bulunulan klasör (içinde `beyin.py` veya `.obsidian` varsa). Göreli yollar bulunulan klasöre göre çözülür. Öncelikli yol geçersizse sonraki aday denenmez.

`config.json` yeri:

- Windows: `%APPDATA%\beyin-web\config.json`; `APPDATA` yoksa `~/.config/beyin-web/config.json`.
- Linux, macOS ve WSL: `XDG_CONFIG_HOME` tanımlıysa `$XDG_CONFIG_HOME/beyin-web/config.json`, yoksa `~/.config/beyin-web/config.json`.

Kurulum bu dosyayı senin yerine yazar; elle de oluşturabilirsin:

| Anahtar | Değer |
| --- | --- |
| `vault` | Vault yolu (metin). |
| `port` | 0–65535 arasında tam sayı; geçersizse 7373. `--port` önceliklidir. |
| `display_name` | Ana Sayfa'daki selamlamada kullanılan ad (metin). |
| `beyin` | `false` ise Beyin çağrıları kapatılır. |
| `read_only` | `true` ise vault'a yazılmaz (`--read-only` ile aynı). |
| `language` | `"tr"` ya da `"en"`; arayüzün varsayılan dili. `--lang` önceliklidir. |
| `backup_dir` | Yedeklerin yazılacağı klasör (mutlak yol). `--backup-dir` önceliklidir. |
| `app_window` | Varsayılan `true`: ayrı uygulama penceresi açar. `false` tarayıcı sekmesi açar; `--browser-tab` o açılış için önceliklidir. |

```json
{
  "vault": "C:\\Users\\KULLANICI\\Documents\\Beyin",
  "port": 7373,
  "display_name": "Deniz",
  "beyin": false
}
```

Arayüz Türkçe ve İngilizcedir (*the interface is available in Turkish and English*). Ayarlar'dan seçtiğin dil tarayıcıda saklanır ve `--lang` ile `language` ayarının önüne geçer. Adresler (`#/projeler`) ve notların içeriği dile göre değişmez.

## Hedefler vault'ta nasıl durur?

Hedefler sıradan Markdown notlarıdır. Obsidian'da ya da ajanınla da yazabilirsin; arayüz hepsini gösterir.

```markdown
---
{
  "kind": "goal",
  "horizon": "year",
  "period": "2026",
  "area": "Öğrenme",
  "visibility": "internal"
}
---
# 12 kitap okumak

- [x] Birinci kitap
- [ ] İkinci kitap
```

- `horizon`: `long` (uzun vadeli), `year` (yıl hedefi) ya da `theme` (yılın teması; adımı olmaz, ilk paragrafı gösterilir).
- İlerleme nottaki görev kutularından sayılır. Arayüzde bir adımı işaretlemek o satırdaki tek karakteri değiştirir.
- Alışkanlık `"kind": "habit"` notudur; yapılan her gün `- 2026-01-12` biçiminde bir satırdır.
- Arayüzden eklenen notlar `goals/` klasörüne yazılır; var olan bir dosyanın üzerine yazılmaz. Not arayüz açıkken başka bir yerde değiştiyse arayüz kendi değişikliğini bırakır ve güncel hali gösterir.
- Silinen hedef ya da alışkanlık yok edilmez: vault'un `.trash` klasörüne (Obsidian'ın çöp kutusu) taşınır ve Hedefler sayfasının altındaki Çöp Kutusu'nda görünür. Oradan geri alınır ya da onay verirsen kalıcı olarak silinir; kendiliğinden hiçbir şey silinmez. Çöp Kutusu `.trash` içindeki başka notlara dokunmaz.
- Başlığı ya da adımların metnini düzeltmek için notu Obsidian'da aç; arayüz metin düzenlemez.
- `"visibility": "private"` bir hedef arayüzde hiç görünmez.

## Yedekler

Yan menüdeki **Yedekler** düğmesi yedek seçicisini açar: “Bu makine” ile son yedekler arasında geçiş yapabilir, “Şimdi yedek al” ile yenisini alabilirsin. Komut satırında `--backup` aynı işi görür. Yedek, tarihli bir ZIP ve yanında `.sha256` olarak vault'un yanındaki `Beyin-yedekler` klasörüne ya da `--backup-dir` / `backup_dir` ile verdiğin yere yazılır. Vault'a bir şey yazılmaz; gizli notlar da yedeğe girer.

- Seçtiğin yedek sarı “Yalnızca görüntüleme” şeridiyle salt okunur açılır; “Kendi vault'una dön” seni ana vault'a götürür.
- En fazla beş yedek tutulur; beşincisinden sonra yenisi alınmaz, önce birini silmen gerekir. Her yedeğin yanındaki silme düğmesi onay ister. En az iki yedek korunur: iki ya da daha az yedek kaldığında silme düğmeleri etkisizdir ve üzerine gelince nedenini söyler.
- “Yedek yükle”, başka bir bilgisayarda alınmış bir ZIP yedeğini bu makineye alır. İş bilgisayarındaki yedeğe evden bakmak gibi.
- beyin-web ilk kez kurulurken yedek klasöründe yedek bulursa “Yedek bulundu” penceresi bir kez çıkar. “Yeni bir vault olarak geri yükle” yedeği mevcut vault'un yanındaki yeni bir klasöre açar; mevcut dosyalara dokunmaz ve beyin-web bir sonraki açılışta yeni klasörü gösterir.
- Geri yüklenen vault'ta güvenlik için Beyin çağrılmaz. Yedeği sen aldıysan vault'taki `.beyin-web-restored` dosyasını silip beyin-web'i yeniden başlat.

Her yedeğin yanındaki indirme düğmesi, gizli notların da şifresiz dosyaya girdiğini hatırlatarak ZIP'i indirir; yedek klasörü bir bulut eşitleme klasöründeyse yedeklerin buluta da gittiği uyarısı gösterilir.

“Şimdi yedek al” penceresinde gizli notları dışarıda bırakabilir ve yedeği parolayla kilitleyebilirsin (`--backup --exclude-private --encrypt`); kilitli `.bwenc` yedek başka bilgisayarda da parolayla açılır, isteğe bağlı `cryptography` kurulumu Linux'ta `sudo apt install python3-cryptography`, Windows'ta `py -m pip install cryptography` ile yapılır.

## Çizimler

Arayüzde karakalem tarzında 31 çizim var: Ana Sayfa karşılamasında, yan menünün altında, sayfa başlıklarında, kart köşelerinde ve boş kutularda. Bunlara ek olarak 16 küçük karalama (spiral, yıldız, kâğıt uçak, XOX…) sayfanın boş kalan yerlerine serpiştirilir; dolu bir sayfada görünmezler. Her yer kendi çizimlerinden birini rastgele seçer; seçim sayfa yeniden yüklenene kadar değişmez.

Kendi çizimini eklemek için dosyayı kurulu kopyadaki `beyin_web/static/img/` klasörüne yuvanın adıyla koy: `hero-palace-benim.png`, `sidebar-tree-2.svg`, `heading-mountains-kis.webp`, `card-window-01.png`, `margin-doodle-kedi.png` gibi (küçük harf, rakam ve tire; PNG, SVG ya da WebP). Arayüz yeniden başlayınca o da seçilenler arasına girer. Kâğıt zemine oturması için arka planı saydam ya da beyaz olmalı. Güncelleme kurulu kopyayı baştan yazar; kendi çizimlerinin bir kopyasını ayrıca sakla ve güncellemeden sonra yeniden koy.

## Beyin için başlatıcı (önizleme)

Depodaki `upstream/beyin_v3_web.py`, Beyin'e eklenebilecek küçük bir başlatıcıdır. Beyin'e alınırsa kurulum `beyin.py web kur` olur ve vault yolu sorulmaz. O zamana kadar dosya tek başına çalışır:

```sh
python3 upstream/beyin_v3_web.py --vault "/home/deniz/Beyin" kur
python3 upstream/beyin_v3_web.py --vault "/home/deniz/Beyin" durum
```

| Komut | Yaptığı |
| --- | --- |
| `kur [--paket ZIP] [--kisayol-yok] [--dil en]` | Dosyada sabitlenen sürümü GitHub'dan indirir (ya da `--paket` ile verileni okur), dosyada yazılı SHA-256 ile doğrular, Beyin'in durum klasöründe `web/<sürüm>/` altına açar ve kısayol bırakır. Özet tutmazsa hiçbir şey yazılmaz. |
| `ac` | Kurulu sürümü bu vault ile açar. |
| `durum` | Kurulu mu, hangi sürüm, güncel mi, çalışıyor mu. |
| `kaldir` | Kısayolu ve kurulu kopyayı siler; vault'a ve ayarlara dokunmaz. |

## Geliştirmek istersen

Statik denetim için önce bir kez `npm ci` çalıştır (Node 20+); ayrıntı [Test rehberinde](docs/TESTING.md#statik-denetim).

```sh
python scripts/check.py quick
python scripts/check.py full
```

Test düzeyleri, tarayıcı hazırlığı, kapsam ve CI için [Test rehberi](docs/TESTING.md). Linux, macOS ve WSL'de gerekirse `python` yerine `python3`, Windows'ta `py -3` kullan. Normal testler sentetik vault kullanır ve dışarı ağ isteği yapmaz; gerçek vault turu yalnızca açıkça seçilen `release` düzeyindedir.

Sürüm paketi: `python3 scripts/build_release.py` her makinede aynı baytları veren ZIP'i ve `.sha256` dosyasını `dist/` altına yazar, sürümü ve özeti başlatıcıya işler. Sürüm sayfasındaki dosyalar bunlardır.

Salt okunur performans ölçümü (kendi vault yolunla):

```sh
python scripts/measure.py VAULT
python scripts/measure.py VAULT --api --no-beyin --repeat 20 --idle 60
```

İlk komut ilk ve tekrar tarama sürelerini, türlere göre sayıları, uyarıları ve belleği yazdırır; ikincisi yerel API'nin sürelerini ve boştaki işlemci kullanımını ekler. Bellek yalnızca `/proc/self/status` olan sistemlerde ölçülür. Beyin çağrılarını da ölçmek için `--no-beyin`'i kaldır.

[Kurulum rehberi](docs/INSTALL.md) · [Performans raporu](docs/PERFORMANCE.md) · [Neler değişti](CHANGELOG.md) · Lisans: [MIT](LICENSE) · [Köken](NOTICE)

## In English

beyin-web is a local web interface for [avenoxbeyin](https://github.com/avenoxai/avenoxbeyin) ("Beyin"), a local second brain for coding agents that keeps everything in Markdown inside an Obsidian vault. It shows what Beyin has written there (projects, tasks, receipts, session cards, rules, knowledge notes) on plain pages, for people who do not want to learn Obsidian. **It needs a vault managed by Beyin; on its own it has nothing to show.** It never writes to Beyin's state folder, reads Beyin only through `doctor` and `context --no-sync`, runs `companion-compact` (Memory → Limits) and `bridge` (Settings → Agent bridges) only after showing a preview you confirm, and writes to the vault only from the Goals page. Python 3.11+, no dependencies, no build step. To install, open your vault in your AI client and ask it to read [beyin-web.md](https://raw.githubusercontent.com/AyberkOzkan/beyin-web/main/beyin-web.md) and install beyin-web; or download the package from the [latest release](https://github.com/AyberkOzkan/beyin-web/releases/latest) and run `python3 -m beyin_web --install --vault "/home/deniz/Beyin"` in its folder. The interface is in Turkish and English (Settings, or `--lang en`); the documentation is in Turkish.

**Memory:** memory limit warnings appear in the top bar in every session; Memory → Limits previews Beyin's archiving before confirmation and lets you copy shortening instructions for your agent when needed.

**Opening and closing:** the shortcut opens the interface in a separate app window without an address bar or tabs (Edge, Chrome or Brave; otherwise a tab in your default browser). Closing the window stops the server shortly after; Settings → **Close the interface** stops it at once, and it also stops itself after half an hour without use. If the server goes away, the open page says so and explains how to start it again; if the same session comes back, the page carries on. Use `--browser-tab` or `"app_window": false` in `config.json` for a browser tab instead.

Home shows incoming work since your last visit, changed notes and tasks, notes changed without a receipt, the last session card and open threads. The last visit is stored only in your browser; opening the interface on another port counts as a first visit.

Click the top bar search box, press `Ctrl+K` (Mac: `⌘K`), or press `/` while not typing to open the same search and jump dialog. Choose a page, project or note by name, or choose “Search all results” to open the search page. Escape closes the dialog; Ctrl+K toggles it. Search tips: local search matches word beginnings; quotes search for an exact phrase (`"last session"`), and exact Turkish letter matches rank first. `cinar` still finds `Çınar`, and `api` still finds `API`. English paths such as `#/projects` also work; the app's own links stay Turkish.

**Hand to agent:** the button on a project or task page copies its current state as a short text to paste into a chat; it writes nothing to the vault.

**Backups:** the **Backups** button in the sidebar switches between “This machine” and recent backups, and “Back up now” takes a new one. `--backup` does the same from the command line: a dated ZIP of the vault (and a `.sha256`) in `Beyin-yedekler` next to the vault, or in `--backup-dir`/`backup_dir`. The backup does not write to the vault; private notes are included.

A backup opens read-only under a yellow “View only” banner. At most five backups are kept; “Upload backup” imports a ZIP backup from another computer, and each backup has a delete button that asks for confirmation; at least two backups are preserved, with an explanatory tooltip on inactive delete buttons when two or fewer remain. On first install, a “Backup found” dialog offers to restore an existing backup as a new vault next to the current one, without touching existing files. Restored vaults do not run Beyin for security; if you made the backup, delete `.beyin-web-restored` in the restored vault and restart beyin-web.

Each backup's download button saves its ZIP after a reminder that private notes are included unencrypted; a warning appears when the backup folder is inside a cloud sync folder.

The “Back up now” dialog can leave private notes out and lock a portable `.bwenc` backup with a password (`--backup --exclude-private --encrypt`); install the optional `cryptography` library with `sudo apt install python3-cryptography` on Linux or `py -m pip install cryptography` on Windows, including on the computer where you open the backup.

**Security:** the server listens only on `127.0.0.1`, with no external requests, telemetry or CDN. The `HttpOnly; SameSite=Strict` cookie carries a session value that becomes invalid when the server stops; the persistent token (`login-token` in the configuration folder) is used only in the login URL. Do not share that URL. The `token` file and the 30-day cookie left by 0.2.0 are removed on first start, so the old token no longer works. `--reuse` finds the running interface through a `running/<port>.json` lock file in the configuration folder. The API also requires a second key received only in the login URL's fragment and stored in origin-specific `localStorage` (including the port), so a program on another port cannot call the API with the cookie alone; `--reuse` verifies that the server knows the session secret without sending it, preventing a program occupying a stopped server's port from receiving session information or the login token.

**Private stays private.** Notes with `visibility: private` and notes in sensitive folders with names such as kasa, şifre, finans, müşteri or gizli never appear on pages, in searches or in the graph. A receipt referring to a hidden source is hidden too. Beyin uses the same privacy rule.

Settings → Agent bridges previews, installs and removes Claude Code and Codex bridges in the agent's settings file for your chosen project folders; beyin-web running in WSL also supports Windows agents, and the bridge never starts WSL when it is shut down.

Writing is enabled by default. The interface changes or moves to `.trash` only goal and habit notes under `goals/`. Permanent deletion from the Bin is available only for goal and habit notes inside `.trash` and cannot be undone. `--read-only` or `"read_only": true` in `config.json` disables all vault writes. Write requests require the page's own origin, JSON and a custom header; a strict CSP blocks remote resources and inline scripts, and private notes are filtered before reaching the interface.

The options and configuration keys are listed in the Turkish tables above; the two newest ones:

| Option | Meaning |
| --- | --- |
| `--browser-tab` | Open in a browser tab instead of an app window for this launch. |

| Configuration key | Value |
| --- | --- |
| `backup_dir` | Absolute path to the backup folder; `--backup-dir` takes precedence. |
| `app_window` | Defaults to `true`: open a separate app window. Set to `false` for a browser tab; `--browser-tab` overrides it for one launch. |
