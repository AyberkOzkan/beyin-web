# Testler

Python 3.11+ ve Node 24 kullanılır. Uygulamanın çalışma zamanı bağımlılığı yoktur;
Selenium ve coverage yalnızca test araçlarıdır. Komutları depo kökünde çalıştırın.
Windows'ta `python` yerine `py -3`, Linux/macOS'ta `python3` kullanılabilir.

| Düzey | Ne zaman | İçerik |
| --- | --- | --- |
| `python scripts/check.py quick` | Her değişiklikte | Python unit, API, kurulum ve depo testleri; Node testleri ve statik denetim |
| `python scripts/check.py full` | Her paket alımında | quick + Edge tarayıcı testleri ve sentetik vault arayüz turu |
| `python scripts/check.py release --vault VAULT` | Push'tan önce | full + Linux quick, kurulum duman testi, gerçek vault turu, özel sözcük/geçmiş denetimi |

`--only python|node|lint|e2e|tour|install|privacy` tek adımı seçer. `--no-node` Node'u
ve statik denetimi atlar; `--verbose` bütün çıktıyı gösterir. `--durations 10` Python 3.12+'da en yavaş
testleri gösterir (3.11'de yok sayılır). Düzey argümanı her zaman gereklidir.
`--only python`, tarayıcı dışındaki Python testlerini çalıştırır.

Son satır `check: passed`, `check: FAILED` veya `check: UNAVAILABLE` olur.
Çıkış kodları sırasıyla 0, 1 ve 3'tür. `--strict` eksik kontrolleri 1 yapar;
CI bu seçeneği kullanır. Başka platforma ait testlerin ve quick/full'daki
release duman testinin atlanması eksik sayılmaz; full'da atlanan tarayıcı testi eksiktir.
`scripts/gate.ps1` aynı sonucu `gate:` son satırıyla veren Windows sarmalayıcısıdır.

## Statik denetim

ESLint, `beyin_web/static/**/*.js` dosyalarında önerilen hata kurallarını uygular;
tarayıcı globalleri ve `sw.js` için ayrıca service worker globalleri tanımlıdır.
Stylelint önerilen hata kurallarıyla `beyin_web/static/**/*.css` dosyalarını,
html-validate önerilen kurallarla `beyin_web/static` altındaki yalnızca `.html`
dosyalarını denetler. ESLint ve Stylelint, `static/vendor/` dosyalarını dışarıda
bırakır. Testler ve betikler bu statik denetime dahil değildir; biçim ve üslup
kuralları eklenmez.

Araçları yalnızca geliştirici makinesinde depo kökünde bir kez kurun (Node 20+;
CI Node 24 kullanır):

```sh
npm ci
python scripts/check.py quick --only lint
```

Uygulama bağımlılıksızdır; bu geliştirme araçları kullanıcıya giden ZIP'e girmez.
`lint`, quick/full/release düzeylerinin hepsinde Node testlerinden sonra çalışır.
Kurulumdan sonra araçlar yerel giriş dosyalarından `node` ile sırayla çağrılır;
denetim ağ kullanmaz ve `npx` çalıştırmaz. Özet her aracın bulgu sayısını gösterir;
bulgular dosya, satır, kural ve iletiyle raporlanır. Bulgu veya araç çökmesi
adımı `failed` yapar.

Stylelint'in `no-descending-specificity` kuralı kapalıdır: bileşen ve sayfa
dosyalarına bölünmüş CSS'te seçicilerin dosya içindeki sırasına dair 41 bulgu
verdi ve hiçbiri hata değildi.

`node_modules/`, araç giriş dosyalarından biri veya `node` yoksa adım `n/a`
olur ve kapıyı düşürmez; açıklaması `araçlar kurulu değil: npm ci` olur.
`--strict` ile aynı eksiklik `unavailable` ve çıkış kodu 1 üretir.
CI her iki işte `npm ci --no-audit --no-fund` ile araçları kurar ve `--strict`
kullanır; eksik kurulum işi kırar. `--no-node`, `--only lint` ile birlikte de
statik denetimi atlar.

## Yeni test nereye yazılır?

| Klasör | Tür ve dosyalar (`test_` öneki ve `.py` son ekiyle) |
| --- | --- |
| `tests/unit/` | Sunucu/alt süreç açmayan mantık: frontmatter, frontmatter_table, links, records, search, tasks, journal, projects, graph, reports, receipts, companion, supersedes, sensitive, obsidian, config, safe_open |
| `tests/api/` | HTTP sunucusu veya alt süreç: api, server, security, robustness, smoke, running, app_closing, beyin_cli, backup, goals, measure, scan, synthetic_vault |
| `tests/install/` | Kurulum, başlatıcı, uygulama penceresi, sürüm paketi: install, launcher, app_window, release, install_smoke |
| `tests/repo/` | Deponun kendisi: vendor, illustrations, conflict_markers, headers, privacy, check_script, ci_workflow |
| `tests/e2e/` | Edge/Selenium ile tarayıcı ve arayüz turu |
| `tests/js/` | Node testleri |

Python paketlerinin `__init__.py` dosyaları vardır. Ortak yardımcılar
`tests/support.py` içindedir: `REPO_ROOT`, `STATIC`, `FIXTURES`, `make_vault()`.
Tarayıcı yardımcıları `tests/e2e/support.py` içindedir. Test verisi
`tests/fixtures/` altında kalır. `scan` ve `synthetic_vault` alt süreç;
`backup`, `goals`, `measure` sunucu çalıştırdığı için API grubundadır.
`headers` depo dosyalarını denetler. Yeni testler sentetik vault kullanır;
gerçek vault yalnızca açıkça istenen release turunda okunur.
Doğrudan keşif de desteklenir: `python -m unittest discover -s tests -t .`.

## Tarayıcı

Edge ve yerel Edge sürücüsü gerekir. Bir sanal ortamda araçları kurun:

```sh
python -m venv .venv
# Activate .venv using your shell's activation command.
pip install -r tests/requirements.txt
```

Edge güncellendikten sonra sürücüyü ağ erişimi olan ayrı hazırlık adımında yenileyin:

```sh
python -c "from selenium import webdriver; o=webdriver.EdgeOptions(); o.add_argument('--headless=new'); webdriver.Edge(options=o).quit()"
```

Testler sürücü indirmez; `SE_EDGEDRIVER`, PATH veya `~/.cache/selenium` kullanılır.
`BEYIN_WEB_TOUR_SHOTS=build/tour` sentetik turun görüntülerini saklar.

## Kapsam

`python scripts/check.py full --coverage` Python dal kapsamını
`build/coverage/python/index.html` ve `coverage.json` dosyalarına,
Node tablosunu `build/coverage/node.txt` dosyasına yazar.
Python coverage kurulu değilse uyarı verir ve testler kapsamsız sürer.
Tarayıcı CDP verisi `build/coverage/browser-raw/` altında, dosya başına bayt yüzdesi
ve hiç çağrılmamış adlı fonksiyonlar `build/coverage/browser.txt` içindedir.
Özet en az kapsanan on dosyayı gösterir. Kapsam eşiği yoktur.
`BEYIN_WEB_JS_COVERAGE` doğrudan keşifte de ham veri klasörünü seçebilir.

## Release ve gizlilik

Windows'ta Linux kontrolü yalnızca zaten çalışan Ubuntu'ya bağlanır;
WSL başlatılmaz. WSL kapalıysa Linux kontrolü eksiktir; gerçek vault turu
Beyin'siz çalışır ve Beyin'li turun eksik olduğu belirtilir. Vault yolunu
`--vault` veya `BEYIN_WEB_TOUR_VAULT` ile verin; Windows sürücü yolu gerekir.
WSL turu salt okunur ve belirteçsiz sunucu açar, Windows'tan erişir;
Beyin durum dosyalarının yol/boyut/zaman bilgisi önce ve sonra karşılaştırılır.
Gerçek vault raporları geçici, depo dışındaki bir klasöre yazılır ve CI'a yüklenmez.
`scripts/tour.py --url URL --vault VAULT --out OUTPUT` var olan belirteçsiz
sunucuyla çalışır; vault yalnızca dosya zamanı karşılaştırmasında kullanılır.
Linux'ta ek quick yerinde çalışır; kurulum dumanı ve gerçek vault turu
Windows dışında “bu platformda yok” sayılır.

Kurulum dumanı yalnızca `BEYIN_WEB_RELEASE=1` ile çalışır; release bunu ayrı adımda
verir. Uygulama ve kısayollar geçici klasörlere kurulur; HTTP yanıtları,
boşta kapanma ve kaldırma denetlenir.

Her düzeyde izlenen metinlerde kişisel kullanıcı yolları ve bulut klasörü adı
denetlenir. Release ayrıca depo dışındaki `~/.config/beyin-web/private-words.txt`
dosyasını okur. Klasörü oluşturup dosyaya satır başına bir özel sözcük yazın
(örnek: `deniz`). Alternatif dosya için `BEYIN_WEB_PRIVATE_WORDS` kullanın;
bu dosyayı depoya eklemeyin. Eksik veya boş liste eksik kontrol sayılır.
İzlenen metin ve `origin/main..HEAD` commit mesajları taranır; `origin/main`
yoksa bütün geçmiş kullanılır. Commit mesajındaki `Co-Authored-By` da bulgudur.
Çıktı sözcükleri göstermeden yalnızca dosya:satır veya kısa commit kimliği verir.

## CI

GitHub Actions bütün push'larda, pull request'lerde ve elle çalışır.
`quick`, Ubuntu'da Python 3.11/3.12/3.13 ve Node 24 matrisidir (15 dakika).
`full`, Windows'ta Python 3.12 ve Node 24 kullanır; test araçlarını ve Edge
sürücüsünü hazırlar, strict full ve kapsamı çalıştırır (45 dakika).
Başarısızlıkta da kapsam ve yalnızca sentetik vault tur görüntüleri 14 gün saklanır.
İş akışı sır kullanmaz; depo izni yalnızca okumadır. `# PIN` işaretleri
eylem sürümlerinin incelemede tam commit kimliklerine sabitleneceği yerlerdir.

## English

Use Python 3.11+ and Node 24 from the repository root. The application has no
runtime dependencies; Selenium and coverage are test tools. On Windows replace
`python` with `py -3`; on Linux/macOS use `python3` if required.

| Level | When | Includes |
| --- | --- | --- |
| `python scripts/check.py quick` | Every change | Python unit, API, installation and repository tests; Node and static analysis |
| `python scripts/check.py full` | Every package intake | quick + Edge browser tests and the synthetic vault UI tour |
| `python scripts/check.py release --vault VAULT` | Before pushing | full + Linux quick, installation smoke, real vault tour and private word/history audit |

Select one step with `--only python|node|lint|e2e|tour|install|privacy`; a level is still
required. `--only python` excludes browser tests. `--no-node` omits Node and static analysis;
`--verbose` prints all output; `--durations 10` lists slow tests on Python 3.12+
and is ignored on 3.11. The final line is `check: passed`, `check: FAILED` or
`check: UNAVAILABLE`, with exit codes 0, 1 and 3. `--strict` converts missing
checks to exit code 1 and is used in CI. Other-platform skips and the release-only
smoke skip in quick/full are expected; skipped browser tests in full are missing.
The Windows `scripts/gate.ps1` wrapper preserves its `gate:` final line.

Install the development-only static tools once with `npm ci` (Node 20+), then use
`python scripts/check.py quick --only lint`, or any level to run lint after Node.
ESLint checks application JavaScript, Stylelint checks CSS (both exclude vendor
files), and html-validate checks HTML. Tests and scripts are outside this scope.
Only recommended error checks are used; `no-descending-specificity` is disabled
because its 41 findings concerned selector order in component/page CSS and none
was a defect. Missing tools or Node produce `n/a`, or `unavailable` with exit code
1 under `--strict`. Findings and tool crashes fail the step. Both CI jobs install
the tools with `npm ci --no-audit --no-fund` before strict checks. The application
remains dependency-free and release ZIPs exclude these tools.

| Directory | Put new tests here when they cover… |
| --- | --- |
| `tests/unit/` | Logic without servers/processes: frontmatter, frontmatter_table, links, records, search, tasks, journal, projects, graph, reports, receipts, companion, supersedes, sensitive, obsidian, config, safe_open |
| `tests/api/` | HTTP or subprocesses: api, server, security, robustness, smoke, running, app_closing, beyin_cli, backup, goals, measure, scan, synthetic_vault |
| `tests/install/` | Installation, launchers, application windows and releases: install, launcher, app_window, release, install_smoke |
| `tests/repo/` | Repository checks: vendor, illustrations, conflict_markers, headers, privacy, check_script, ci_workflow |
| `tests/e2e/` | Edge/Selenium browser behaviour and UI tours |
| `tests/js/` | Node tests |

Python filenames remain `test_NAME.py`; packages contain `__init__.py`.
Shared `REPO_ROOT`, `STATIC`, `FIXTURES` and `make_vault()` live in
`tests/support.py`; browser helpers in `tests/e2e/support.py`; fixtures stay in
`tests/fixtures/`. `backup`, `goals` and `measure` start servers; `scan` and
`synthetic_vault` start subprocesses, so they belong to API. `headers` checks the
repository. Tests use synthetic vaults; only an explicit release tour reads a real
vault. Direct discovery remains `python -m unittest discover -s tests -t .`.

Browser tests require Edge, a virtual environment and
`pip install -r tests/requirements.txt`. Refresh the driver after Edge updates,
in a separate preparation step with network access:

```sh
python -c "from selenium import webdriver; o=webdriver.EdgeOptions(); o.add_argument('--headless=new'); webdriver.Edge(options=o).quit()"
```

Tests never download drivers: they use `SE_EDGEDRIVER`, PATH or
`~/.cache/selenium`. `BEYIN_WEB_TOUR_SHOTS=build/tour` saves synthetic tour images.

`python scripts/check.py full --coverage` writes Python branch coverage to
`build/coverage/python/index.html` and `coverage.json`, Node's table to
`build/coverage/node.txt`, CDP data to `build/coverage/browser-raw/`, and browser
byte percentages plus uncalled named functions to `build/coverage/browser.txt`.
Missing coverage emits a warning and tests continue. The summary lists the ten
least covered files. There are no coverage thresholds.
`BEYIN_WEB_JS_COVERAGE` also selects raw output during direct discovery.

On Windows release uses only an already running Ubuntu; it never starts WSL.
With WSL stopped, Linux quick is missing and a Beyin-free real vault tour runs,
while reporting the missing Beyin-enabled tour. Supply an absolute Windows drive
path through `--vault` or `BEYIN_WEB_TOUR_VAULT`. The WSL tour starts a read-only,
token-free server, connects from Windows, and compares Linux Beyin state file
path/size/mtime metadata before and afterwards. Real vault reports go to a private
temporary directory outside the repository and CI artifacts.
`scripts/tour.py --url URL --vault VAULT --out OUTPUT` uses an existing token-free
server and uses the vault only for metadata comparison. On Linux the extra quick
check runs locally. Installation smoke and real vault tours are inapplicable
outside Windows. Smoke runs only with `BEYIN_WEB_RELEASE=1`, supplied by release,
and installs into temporary application/shortcut locations. It checks HTTP
responses, idle shutdown and removal.

Every level checks tracked text for personal user paths and a cloud folder name.
For release, create `~/.config/beyin-web/private-words.txt` outside the repository
and put one word on each line (example: `deniz`). Set `BEYIN_WEB_PRIVATE_WORDS`
for a different location. Never commit this file. A missing/empty list is a
missing check. Tracked text and `origin/main..HEAD` commit messages are scanned;
without `origin/main`, all history is scanned. `Co-Authored-By` in a commit message
is also a finding. Reports show only file:line or short commit identifiers.

CI runs on every push, pull request and manual dispatch. `quick` uses Ubuntu,
Python 3.11/3.12/3.13 and Node 24 (15 minutes). `full` uses Windows, Python 3.12,
Node 24, prepared test tools and an Edge driver; it runs strict full with coverage
(45 minutes). Coverage and synthetic-only tour images are uploaded even on
failure and retained for 14 days. CI uses no secrets and read-only contents
permission. Action `# PIN` markers await full commit identifiers during review.
