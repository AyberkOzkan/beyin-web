English: see [In English](#in-english).

# İlk çalıştırma rehberi

beyin-web, [avenoxbeyin](https://github.com/avenoxai/avenoxbeyin) (Beyin) kurulu Obsidian vault'unuzdaki kayıtları tarayıcıda okumanızı sağlar. Vault, notlarınızın bulunduğu klasördür. **Önce Beyin'i kurmuş olmalısınız:** arayüzün gösterdiği görevleri, işlem kayıtlarını ve hafıza dosyalarını Beyin yazar; Beyin'siz bir klasörde sayfaların çoğu boş kalır. Bu adımlar notlarınızı değiştirmez; Obsidian açık kalabilir.

> **Kısa yol:** Python kuruluysa depo klasöründe `scripts/beyin-web --install --vault "VAULT YOLU"` (Windows'ta `scripts\beyin-web.cmd --install --vault "VAULT YOLU"`) komutunu bir kez çalıştırın; masaüstünüze ya da uygulama menünüze bir **Beyin Web** kısayolu gelir ve sonrası çift tıktır. Ayrıntısı [README](../README.md#kurulum)'de. Aşağıdaki adımlar kurmadan, terminalden çalıştırmayı anlatır.

## 1. Python'u denetleyin

Linux ve macOS'ta Terminal'i, Windows'ta Başlat menüsünden PowerShell'i açın. WSL kullanıyorsanız WSL terminalini açın.

| Ortam | Komut | Beklenen çıktı |
|---|---|---|
| Linux ve macOS | `python3 --version` | `Python 3.11.x` veya daha yeni bir sürüm, örneğin `Python 3.12.10`. |
| Windows | `py -3 --version` | `Python 3.11.x` veya daha yeni bir sürüm. `py` yoksa `python --version` deneyin. |
| WSL | `python3 --version` | WSL içinde kurulu Python'un `Python 3.11.x` veya daha yeni sürümü. |

Komut bulunamıyorsa ya da sürüm 3.11'den eskiyse önce Python 3.11 ya da üstünü kurun. Ubuntu 22.04'te `python3` 3.10'dur: `sudo apt install python3.11` 3.11'i yanına kurar, `python3`'ü değiştirmez; başlatıcı onu kendisi bulur. Windows'ta kurulumda Python'u PATH'e ekleme seçeneğini işaretleyin, ardından terminali yeniden açın. WSL, Windows'taki Python kurulumundan ayrı bir ortamdır. Uygulama için pip paketi veya Node kurulumu gerekmez. Güncel Edge, Chrome ya da Firefox kullanın.

## 2. Depoyu edinin ve klasöre girin

Parolalı yedek isteğe bağlıdır ve `cryptography` kütüphanesini ister; kurulu değilse uygulama yine çalışır, yalnızca o seçenek görünmez. Linux: `sudo apt install python3-cryptography`; Windows: `py -m pip install cryptography`.

Bu deponun sayfasındaki **Code → Download ZIP** ile dosyaları indirin ve ZIP'i açın; Git kullanıyorsanız kendi depo adresinizden klonlayabilirsiniz. İçinde `README.md`, `beyin_web` ve `scripts` bulunan klasörü bulun. Örnekler klasörü `projects/beyin-web` olarak yerleştirdiğinizi varsayar; başka yere açtıysanız yolu değiştirin.

Linux ve macOS:

```sh
cd "$HOME/projects/beyin-web"
```

Windows PowerShell:

```powershell
cd "$HOME\projects\beyin-web"
```

WSL'den Windows'taki depoya erişim:

```sh
cd "/mnt/c/Users/KULLANICI/projects/beyin-web"
```

`KULLANICI` örnek bir yer tutucudur; kendi Windows kullanıcı klasörünüzün adını yazın. Başlatıcılar kurulum yapmaz, dosya yazmaz ve WSL'i başlatmaz.

## 3. Vault yolunu bulun ve açın

Obsidian'da bir notun bulunduğu klasörü Dosya Gezgini/Finder ile açın ve vault'un en üst klasörünü bulun. Bu klasörde genellikle gizli `.obsidian` klasörü ve not klasörleriniz vardır. Tek bir `.md` dosyasını veya onun alt klasörünü seçmeyin. Klasörün tam yolunu kopyalayın; boşluk veya Türkçe harf varsa da tırnak içinde kullanın.

Linux ve macOS:

```sh
scripts/beyin-web --vault "$HOME/Documents/Beyin" --open
```

Windows PowerShell veya Komut İstemi:

```text
scripts\beyin-web.cmd --vault "C:\Users\KULLANICI\Documents\Beyin" --open
```

WSL terminali, vault Windows'taysa:

```sh
scripts/beyin-web --vault "/mnt/c/Users/KULLANICI/Documents/Beyin" --open
```

Beyin'in çalışma zamanı başka ortamdaysa `--no-beyin` ekleyin. Örneğin Beyin yalnız WSL'de çalışıyorsa Windows komutu şöyle olur:

```text
scripts\beyin-web.cmd --vault "C:\Users\KULLANICI\Documents\Beyin" --open --no-beyin
```

Terminal açık kalır ve şu biçimde bir satır gösterir:

```text
beyin-web adresi: http://127.0.0.1:7373/?t=…
```

Bu, kendi bilgisayarınızdaki uygulamanın adresidir. `…` burada örnektir; terminaldeki gerçek adresi bütünüyle kullanın. Port değişebilir. `--open` tarayıcıyı açar; açmazsa adresi kopyalayıp tarayıcıya yapıştırın.

`?t=…` kısmı giriş belirtecidir. Sunucu bunu denetleyip tarayıcıya bir oturum çerezi koyar, sonra adres çubuğundan kaldırır. Böylece aynı bilgisayarda belirteci bilmeyen bir kullanıcı veya başka bir web sayfası notlarınıza erişemez. **Belirteçli adresi başkasıyla paylaşmayın.** Belirteç vault dışında, ayar klasöründeki `login-token` dosyasında tutulur; uygulama bu dosyayı ilk çalıştırmada oluşturur.

## 4. Kapatın veya boşta kapanmayı seçin

Sunucunun çalıştığı terminale dönüp **Ctrl+C** basın. Yalnız tarayıcı sekmesini kapatmak sunucuyu kapatmaz.

15 dakika kullanılmayınca kapanması için (Windows'ta başlatıcı adını `scripts\beyin-web.cmd` ile değiştirin):

```sh
scripts/beyin-web --vault "$HOME/Documents/Beyin" --open --idle-exit 15
```

`--idle-exit` pozitif tam sayı olarak dakika alır; varsayılan olarak kapalıdır. Süre, fare, dokunma ya da klavye kullanılmadığı andan sayılır; açık bir sekmenin arka planda yaptığı güncellemeler süreyi uzatmaz. Sunucu kapandıktan sonra açık sekme bağlantı hatası gösterir; arayüzü yeniden başlatın.

## 5. İsteğe bağlı kolaylıklar

Her seferinde `--vault` yazmamak için ortam değişkenini kendiniz tanımlayabilirsiniz. Bu komutlar yalnız o terminal oturumu için geçerlidir.

Linux, macOS ve WSL (WSL'de vault yolunu `/mnt/c/…` ile değiştirin):

```sh
export BEYIN_VAULT="$HOME/Documents/Beyin"
scripts/beyin-web --open
```

Windows PowerShell:

```powershell
$env:BEYIN_VAULT = "C:\Users\KULLANICI\Documents\Beyin"
scripts\beyin-web.cmd --open
```

Alternatif olarak `config.json` dosyasını kendiniz oluşturun:

- Windows: `%APPDATA%\beyin-web\config.json`; `APPDATA` yoksa kullanıcı ev klasöründeki `.config/beyin-web/config.json`.
- Linux, macOS ve WSL: `XDG_CONFIG_HOME` tanımlıysa onun altındaki `beyin-web/config.json`, yoksa `~/.config/beyin-web/config.json`.

Windows örneği (JSON içinde ters eğik çizgiler iki kez yazılır):

```json
{
  "vault": "C:\\Users\\KULLANICI\\Documents\\Beyin",
  "port": 7373,
  "display_name": "KULLANICI",
  "beyin": false
}
```

Linux/macOS için `vault` değerini `/home/KULLANICI/Documents/Beyin` veya `/Users/KULLANICI/Documents/Beyin`, WSL için `/mnt/c/Users/KULLANICI/Documents/Beyin` yapın. Tam yolu yazın; JSON içindeki `~` ve `$HOME` genişletilmez. Yalnız `vault`, `port`, `display_name`, `beyin`, `read_only` ve `language` anahtarları desteklenir. `language` `"tr"` ya da `"en"` olur ve arayüzün varsayılan dilini seçer; dili tarayıcıda üst çubuktaki **English** / **Türkçe** düğmesiyle de değiştirebilirsiniz. `beyin: false` yalın kipi seçer; Beyin'i kullanmak için bu anahtarı kaldırın veya `true` yapın. Ayar klasörünü vault'un içinde oluşturmayın.

Vault keşfi `--vault`, ardından `BEYIN_VAULT`, ardından `config.json` sırasındadır. Hiçbiri yoksa bulunulan klasörde `beyin.py` veya `.obsidian` aranır. Göreli yollar terminalin çalışma klasörüne göre çözülür; seçilmiş yol geçersizse diğer adaylara geçilmez.

POSIX sistemlerde başlatıcıya sembolik bağ oluşturmayı isterseniz kendiniz yapın. Örnek, depoyu `$HOME/projects/beyin-web` altında varsayar:

```sh
mkdir -p "$HOME/.local/bin"
ln -s "$HOME/projects/beyin-web/scripts/beyin-web" "$HOME/.local/bin/beyin-web"
"$HOME/.local/bin/beyin-web" --open
```

Son komut vault'un `BEYIN_VAULT` veya `config.json` ile ayarlanmasını gerektirir. `~/.local/bin` PATH'teyse yalnız `beyin-web --open` yazabilirsiniz. Sembolik bağ depoyu bulur ve bulunduğunuz klasörü değiştirmez.

Windows'ta masaüstünde sağ tıklayıp **Yeni → Kısayol** seçin. Hedef olarak kendi depo ve vault yollarınızla şunu yazın:

```text
"C:\Users\KULLANICI\projects\beyin-web\scripts\beyin-web.cmd" --vault "C:\Users\KULLANICI\Documents\Beyin" --open --no-beyin
```

Beyin Windows'ta çalışıyorsa `--no-beyin` seçeneğini kaldırın. Kısayol yalnız tıkladığınızda çalışır; WSL açmaz. Bu kolaylıkların hiçbirini başlatıcı sizin yerinize oluşturmaz.

## 6. Sık sorunlar

| Durum veya görünen metin | Çözüm |
|---|---|
| Port dolu | Varsayılan 7373 doluysa sıradaki boş port aranır (sonraki 20 porta kadar). Terminaldeki adresi kullanın. Gerekirse `--port 7400` verin. |
| `Vault bulunamadı. --vault ile var olan bir vault klasörü belirtin.` | Klasörün tam yolunu, tırnakları ve ortam değişkenini denetleyin. WSL'de `C:\…` yerine `/mnt/c/…` kullanın. |
| `Bu sayfayı açmak için terminalde gösterilen belirteçli adresi kullanın.` | Çerez yok veya geçersiz. Terminaldeki tam belirteçli adresi yeniden açın; yeni tarayıcı/profil de bu adresle giriş yapmalıdır. |
| Sayfa boş veya yazı tipi yok | Zorla yenileyin (`Ctrl+Shift+R`; macOS'ta `Cmd+Shift+R`). Gerekirse bu yerel adresin tarayıcı önbelleğini temizleyip terminaldeki adresi yeniden açın. |
| `Beyin bulunamadı; yalın kipte çalışıyor.` | Yerel notlar, projeler, günlükler, grafik ve kelime araması çalışır. Beyin başka ortamdaysa `--no-beyin` verin veya uygulamayı Beyin'in çalıştığı ortamda açın. |
| `Tarayıcı açılamadı. Terminaldeki adresi tarayıcıda açın.` veya WSL'de tarayıcı açılmıyor | Terminaldeki tam adresi Windows tarayıcısında elle açın. WSL'de `--open`, varsa `wslview`, yoksa Windows'un `rundll32.exe url.dll,FileProtocolHandler` yolunu kullanır. |
| `Python 3.11 ya da üstü bulunamadı. Python 3.11 ya da üstünü kurun.` | Python'u ve PATH ayarını denetleyin, terminali yeniden açın. Linux ve macOS'taki başlatıcı `python3.14`'ten `python3.11`'e kadar sürümlü adları, sonra `python3` ve `python`'u dener ve 3.11'den eskisini atlar. |
| `Unknown option: -P` | Komut Python 3.10 ya da daha eskisiyle çalıştı (Ubuntu 22.04'te `python3` 3.10'dur). `scripts/beyin-web`'i kullanın ya da 3.11'i tam adıyla çağırın (`python3.11`). Sistemin `python3`'ünü başka sürüme yönlendirmeyin; Ubuntu'nun kendi araçları ona bağlıdır. |
| `Sunucu başlatılamadı. Ayarları ve kullanılabilir portları kontrol edin.` | Ayar klasörünün vault dışında olduğunu ve seçilen port aralığının kullanılabildiğini denetleyin. |

Diğer seçenekler ve sınırlar için [README](../README.md).


## In English

beyin-web lets you read records from an Obsidian vault managed by [avenoxbeyin](https://github.com/avenoxai/avenoxbeyin) (Beyin) in your browser. A vault is the folder containing your notes. **Install Beyin first:** it writes the tasks, receipts and memory files shown by the interface. Most pages will be empty in a folder without Beyin. These steps leave your notes unchanged; Obsidian can stay open.

> **Shortcut:** if Python is installed, run `scripts/beyin-web --install --vault "VAULT PATH"` once from the repository folder (on Windows, `scripts\beyin-web.cmd --install --vault "VAULT PATH"`). This adds a **Beyin Web** shortcut to your desktop or application menu. See the [README](../README.md#kurulum) for details. The steps below explain how to run from a terminal without installing.

### 1. Check Python

Open Terminal on Linux or macOS, or PowerShell from the Windows Start menu. If you use WSL, open its terminal.

| Environment | Command | Expected output |
|---|---|---|
| Linux and macOS | `python3 --version` | `Python 3.11.x` or newer, for example `Python 3.12.10`. |
| Windows | `py -3 --version` | `Python 3.11.x` or newer. If `py` is unavailable, try `python --version`. |
| WSL | `python3 --version` | Python installed inside WSL, version `Python 3.11.x` or newer. |

If the command is unavailable or the version is older than 3.11, install Python 3.11 or newer first. On Ubuntu 22.04, `python3` is 3.10: `sudo apt install python3.11` installs 3.11 alongside it without replacing `python3`; the launcher finds it automatically. On Windows, select the option to add Python to PATH during installation, then reopen the terminal. WSL has its own Python installation, separate from Windows. No pip packages or Node installation are needed. Use a recent Edge, Chrome or Firefox browser.

### 2. Get the repository and open its folder

Choose **Code → Download ZIP** on the repository page and extract the archive, or clone your repository URL with Git. Find the folder containing `README.md`, `beyin_web` and `scripts`. These examples assume you placed it in `projects/beyin-web`; adjust the path if you chose somewhere else.

Linux and macOS:

```sh
cd "$HOME/projects/beyin-web"
```

Windows PowerShell:

```powershell
cd "$HOME\projects\beyin-web"
```

Accessing the Windows repository from WSL:

```sh
cd "/mnt/c/Users/USER/projects/beyin-web"
```

`USER` is a placeholder: replace it with the name of your Windows user folder. The launchers do not install anything, write files or start WSL.

### 3. Find your vault and open it

Open a note's folder from Obsidian in File Explorer or Finder, then find the vault's top folder. It usually contains a hidden `.obsidian` folder and your note folders. Choose the vault itself rather than a single `.md` file or a subfolder. Copy its full path and keep it in quotes, including when it contains spaces or Turkish letters.

Linux and macOS:

```sh
scripts/beyin-web --vault "$HOME/Documents/Beyin" --open
```

Windows PowerShell or Command Prompt:

```text
scripts\beyin-web.cmd --vault "C:\Users\USER\Documents\Beyin" --open
```

WSL terminal, with the vault on Windows:

```sh
scripts/beyin-web --vault "/mnt/c/Users/USER/Documents/Beyin" --open
```

Add `--no-beyin` if Beyin runs in another environment. For example, if Beyin runs only in WSL, use this Windows command:

```text
scripts\beyin-web.cmd --vault "C:\Users\USER\Documents\Beyin" --open --no-beyin
```

The terminal stays open and prints a line in this form:

```text
beyin-web adresi: http://127.0.0.1:7373/?t=…
```

This is the application's address on your own computer. The `…` is a placeholder; use the full address printed in your terminal. The port may differ. `--open` opens your browser; if it does not, copy the address into the browser yourself.

The `?t=…` part is a login token. The server checks it, sets a session cookie in the browser and removes it from the address bar. This prevents another user on the same computer, or another web page, from accessing your notes without the token. **Do not share the address containing the token.** The token is stored outside the vault in `login-token` in the configuration folder, created on first launch.

### 4. Stop the server or set an idle timeout

Return to the terminal running the server and press **Ctrl+C**. Closing the browser tab alone leaves the server running.

To stop after 15 minutes without activity (on Windows, replace the launcher name with `scripts\beyin-web.cmd`):

```sh
scripts/beyin-web --vault "$HOME/Documents/Beyin" --open --idle-exit 15
```

`--idle-exit` takes a positive whole number of minutes and is disabled by default. The timer counts from the last mouse, touch or keyboard activity; background updates from an open tab do not extend it. Once the server stops, an open tab shows a connection error. Start the interface again to reconnect.

### 5. Optional conveniences

Set an environment variable to avoid typing `--vault` each time. These commands apply only to the current terminal session.

Linux, macOS and WSL (in WSL, change the vault path to `/mnt/c/…`):

```sh
export BEYIN_VAULT="$HOME/Documents/Beyin"
scripts/beyin-web --open
```

Windows PowerShell:

```powershell
$env:BEYIN_VAULT = "C:\Users\USER\Documents\Beyin"
scripts\beyin-web.cmd --open
```

Alternatively, create `config.json` yourself:

- Windows: `%APPDATA%\beyin-web\config.json`; if `APPDATA` is unset, `.config/beyin-web/config.json` in your home folder.
- Linux, macOS and WSL: `beyin-web/config.json` under `XDG_CONFIG_HOME` if set, otherwise `~/.config/beyin-web/config.json`.

Windows example (backslashes must be doubled in JSON):

```json
{
  "vault": "C:\\Users\\USER\\Documents\\Beyin",
  "port": 7373,
  "display_name": "USER",
  "beyin": false
}
```

On Linux/macOS, set `vault` to `/home/USER/Documents/Beyin` or `/Users/USER/Documents/Beyin`; in WSL, use `/mnt/c/Users/USER/Documents/Beyin`. Write the full path: JSON does not expand `~` or `$HOME`. The supported keys are `vault`, `port`, `display_name`, `beyin`, `read_only` and `language`. Set `language` to `"tr"` or `"en"` to choose the default interface language, or switch with the **English** / **Türkçe** button in the browser's top bar. `beyin: false` selects plain mode; remove this key or set it to `true` to use Beyin. Keep the configuration folder outside your vault.

The vault is selected from `--vault`, then `BEYIN_VAULT`, then `config.json`. If none is set, the current folder is checked for `beyin.py` or `.obsidian`. Relative paths resolve from the terminal's working folder. If the selected path is invalid, the application does not try the remaining candidates.

On POSIX systems, you can create a symbolic link to the launcher yourself. This example assumes the repository is in `$HOME/projects/beyin-web`:

```sh
mkdir -p "$HOME/.local/bin"
ln -s "$HOME/projects/beyin-web/scripts/beyin-web" "$HOME/.local/bin/beyin-web"
"$HOME/.local/bin/beyin-web" --open
```

The last command requires a vault set through `BEYIN_VAULT` or `config.json`. If `~/.local/bin` is on PATH, you can use `beyin-web --open`. The symbolic link finds the repository and keeps your current working folder.

On Windows, right-click the desktop and choose **New → Shortcut**. Use this target with your own repository and vault paths:

```text
"C:\Users\USER\projects\beyin-web\scripts\beyin-web.cmd" --vault "C:\Users\USER\Documents\Beyin" --open --no-beyin
```

Remove `--no-beyin` if Beyin runs on Windows. The shortcut runs only when clicked and does not start WSL. The launcher does not create any of these conveniences for you.

### 6. Troubleshooting

| Situation or message | What to do |
|---|---|
| Port in use | If the default port 7373 is occupied, the server tries up to 20 subsequent ports. Use the address printed in the terminal, or specify `--port 7400`. |
| `Vault bulunamadı. --vault ile var olan bir vault klasörü belirtin.` | Check the full folder path, quotes and environment variable. In WSL, use `/mnt/c/…` instead of `C:\…`. |
| `Bu sayfayı açmak için terminalde gösterilen belirteçli adresi kullanın.` | The cookie is missing or invalid. Reopen the full token address from the terminal. A new browser or profile also needs this address to sign in. |
| Blank page or missing font | Force a refresh (`Ctrl+Shift+R`, or `Cmd+Shift+R` on macOS). If needed, clear the browser cache for this local address and reopen the terminal's address. |
| `Beyin bulunamadı; yalın kipte çalışıyor.` | Local notes, projects, journals, the graph and word search still work. If Beyin runs elsewhere, add `--no-beyin` or launch the application in Beyin's environment. |
| `Tarayıcı açılamadı. Terminaldeki adresi tarayıcıda açın.`, or the browser does not open in WSL | Open the full terminal address in your Windows browser manually. In WSL, `--open` uses `wslview` if available, otherwise Windows' `rundll32.exe url.dll,FileProtocolHandler`. |
| `Python 3.11 or newer was not found. Please install Python 3.11 or newer.` | Check Python and PATH, then reopen the terminal. On Linux and macOS, the launcher tries versioned names from `python3.14` through `python3.11`, then `python3` and `python`, skipping versions older than 3.11. |
| `Unknown option: -P` | The command ran with Python 3.10 or older (Ubuntu 22.04's `python3` is 3.10). Use `scripts/beyin-web` or call 3.11 explicitly with `python3.11`. Keep the system's `python3` pointing to its original version: Ubuntu's own tools depend on it. |
| `Sunucu başlatılamadı. Ayarları ve kullanılabilir portları kontrol edin.` | Check that the configuration folder is outside the vault and that the selected port range is available. |

See the [README](../README.md) for further options and limits.
