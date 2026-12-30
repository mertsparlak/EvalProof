# Dataset Sürümü Karşılaştırması

Durum: A ve B dilimleri uygulandı ve doğrulandı.

## Hedef

Eğitimden önce iki dataset sürümü arasındaki farkları görünür kılmak:
Hangi ölçüm, hangi dosyada ve ne kadar değişti? Sonraki dilimde,
beyan edilen model girdilerinin split'ler arası sızıntısında hangi girdi
grubu yeni, artık gözlenmiyor veya etkisini değiştirdi?

İki ham dataset'i tekrar taramak yerine saklanmış EvalProof raporlarını
karşılaştır. Böylece geçmiş sürüme erişim gerekmez ve iki taramanın
kapsamını karşılaştıran kişiden gizlemeyiz. Bu araç satır diff'i,
kalite puanı, otomatik düzeltme veya eğitim sonucu tahmini değildir.

## Teslimat Sırası

| Dilim | Teslimat | Kapı |
| --- | --- | --- |
| A | İki `profile` raporunu karşılaştıran CLI ve bağımsız JSON raporu | Gerçek `profile` ile üretilmiş iki sürümde doğru paydalar ve güvenli kapsam davranışı |
| B | Aynı CLI ile iki `scan` raporu; yalnız exact split-input sızıntısında doğrulanabilir grup farkı | Satır ekleme ve yeniden sıralama sahte yeni/kapanan grup üretmiyor; eksik kapsamda sonuç sınırlanıyor |

Her dilim ayrı teslim edilebilir. GUI'ye karşılaştırma görünümü iki
dilimin de dışında; önce rapor dili ve kullanıcı iş akışı doğrulanmalı.
Mevcut GUI, `scan`, `profile`, default CI ve dedup opt-in değişmez.

## Komut ve Girdi

`evalproof compare BASELINE_REPORT CANDIDATE_REPORT [--json] [--output PATH]`

Örnek iş akışı:

```text
evalproof profile dataset-v1 --json --output reports/v1-profile.json
evalproof profile dataset-v2 --json --output reports/v2-profile.json
evalproof compare reports/v1-profile.json reports/v2-profile.json
evalproof compare reports/v1-profile.json reports/v2-profile.json --json --output reports/profile-diff.json
```

- Soldaki baseline, sağdaki candidate. Fark her zaman candidate eksi
  baseline. Aynı tipten iki desteklenen EvalProof 1.0 raporu gerekir.
  `report_type: profile` profili, `scan` zarfı taramayı tanımlar.
  A diliminde scan girdisi açıkça desteklenmiyor hatası verir; B eklediğinde
  iki tip birbirine karıştırılamaz.
- Yol girdileri normal yerel dosyalardır. Dizin, stdin, URL, glob ve
  üçüncü taraf raporları yok. Yalnız UTF-8 JSON; BOM kabul edilir.
  Tekrarlı JSON anahtarı, NaN/Infinity, bilinen alanlarda yanlış tip
  ve belirsiz eşleştirme anahtarı hatadır. Bilinmeyen ek alanlar atlanır.
  Karşılaştırma yalnız kullandığı sözleşme alanlarını doğrular, kanıt
  metnini veya bilinmeyen alanları yeniden yayımlamaz.
- Her girdi için 64 MiB sınır; en fazla sınır + 1 byte oku. Fazlasında
  raporun bir kısmını kıyaslama. Büyük scan raporu için ayrı klasörde
  seçili kural ile tekrar rapor üretmek mümkün.
- Varsayılan çıktı terminal özeti ve diske yazmaz. Sadece `--json` saf
  JSON'u stdout'a verir. `--json --output PATH` mevcut atomik yazıcıyla
  açıkça seçilen dosyayı yazar; stdout'ta yalnız yazım onayı olur.
  Çözülmüş yol ve mevcut dosya kimliği üzerinden girdiyle çakışan
  hedefi reddet; symlink ve hardlink üzerinden girdi ezilmesin.
- Exit `0`: kıyaslama tamamlandı, farklar veya kısmi kapsam olsa da.
  `2`: hatalı CLI kullanımı, `--json` olmadan `--output` veya çıktı
  hedefi bir girdi. `3`: geçersiz/uyumsuz rapor, desteklenmeyen sürüm veya
  boyut sınırı. `4`: girdi bulunamadı ya da okunamadı. `5`: çıktı
  yazılamadı. `6`: beklenmeyen dahili hata. `1` ve `--fail-on` yok.

## A: Profil Farkı

1. Artifact'ları büyük/küçük harfe duyarlı, köke göre POSIX path ile eşleştir.
   Ayrı köklerdeki `data/train.jsonl` eşleşir. Tek tarafta görülen path
   `baseline_only` veya `candidate_only`; bunlar silme/ekleme kanıtı
   değildir, seçim değişmiş olabilir. Aynı içeriğe bakarak rename çıkarma.
2. Eşleşen artifact'ta ölçüm anahtarı `measurement_id + scope`
   (`artifact` veya `field` ve tam alan adı). Aynı artifact rol kümesi ve
   aynı `unit`, `method`, kanonik `parameters` gerekir. Rol sırası
   önemsizdir; seçim sırası gibi anlamlı parametre dizileri sıralanmaz.
   Bir taraf eksikse sıfır yazma. Mevcut [Measurement sözleşmesi](../01-concepts/finding-model-and-schema.md#measurement-contract)
   normalizasyonun kaynağıdır; package sürümü farklı olsa da aynı ölçüm
   yöntemi ve parametreler yeterlidir.
3. Her metrik için iki değer, iki `population_count` ve coverage göster.
   Delta ancak iki artifact `indexed`, iki ölçüm `complete`, sözleşmeleri
   uyumlu ve iki değer de mevcutsa hesaplanır. Sıfır değer geçerlidir; null
   ve boş oran paydası sayısal fark üretmez. `partial` değerler yalnız
   gözlem olarak yan yana gösterilir. Payda değişimi farkı engellemez,
   görünür kalır. Bu, aynı kohortun izlendiği iddiası değildir.
4. İlk destek: satır sayısı, reddedilen kayıt oranı, exact duplicate
   oranı, sample ID coverage, her kanonik alanın coverage oranı ve metin
   uzunluğu `min/max/p50/p95`. Bölme ve yeniden ölçüm yok. Oran farkını
   JSON'da `fraction` olarak, terminalde yüzde puanı olarak yaz.
   Kanonik alanlar ve uzunluk bileşenleri ayrı karşılaştırma satırlarıdır.
   Histogramdaki top-N sınıfları eksik olabilir; kategorik dağılım ve
   diğer bilinmeyen aileler v1 kapsamı dışı olarak özetlenir, değerleri
   kopyalanmaz. Artifact hash'i aritmetik delta değil, yalnız aynı
   yöntem ve `fingerprint_basis` altında `same` veya `different` verir.
   Bu sonuç yalnız fingerprint'in iddia ettiği içeriğe aittir; byte
   veya satır kimliği eşitliği olarak yorumlanmaz.
5. Terminal her metrikte artışı 'iyileşme' veya 'regresyon' olarak
   renklendirmez. Örneğin uzunluk p95 değişimi bir ölçümdür, hata değil.
   Karşılaştırılamayan satırların sayısını ve nedenlerini görünür kıl.

## B: Sızıntı ve Scan Kapsamı

1. İki gerçek `scan` raporundaki aktif kural listesinin birleşimi için
   bulgu adetlerini göster. Aktif olmayan kuralda sayı null; aktif
   olmasına rağmen bulgu bulunmadığında **raporlanan** sayı 0. Genel rule
   adetleri yalnız gözlem; algılayıcı ayarları raporlanmadan 'iyileşti',
   'temiz', 'yeni sorun' ya da sayısal delta iddiası yok.
2. İlk semantik bulgu karşılaştırması yalnız
   `contamination.split_input_overlap`. Eşleşme anahtarı yönlü
   `(source_split, target_split, evidence.input_hash)`. Tüm finding
   fingerprint'leri satır/path ve kanıt içerdiğinden sürümler arası
   kimlik olamaz. Ne ham ID'lerle ne de yaklaşık metinle eşleme yap.
3. Yön bazında iki raporda da kural aktif, tool sürümü aynı, pair
   coverage `applied`, iki tarafın path kümeleri ve bu path'lerdeki tam
   `model_inputs` seçimi aynı olmalı. Her popülasyonun toplamı biliniyor ve
   karşılaştırılabilir satırı sıfırdan büyük olmalı. İki raporda da
   ilgili yönün grup başına pozitif `affected_target_rows` toplamını
   pair coverage'daki toplamla doğrula. Tekil grup anahtarı ve eksiksiz
   grup kanıtı gerekir; örnek satır listesinin kısaltılması tam grup
   adedini geçersiz kılmaz. Bu kontroller geçmezse yön için deltalara
   ve grup durumlarına abstain; görülen coverage ve nedeni göster.
4. Karşılaştırılabilen yönde `added`, `no_longer_observed` ve
   `retained` grup adetlerini hesapla. İki tarafta da görülen grubun
   etkilenmiş hedef satır sayısı değişebilir. Her yön için önce/sonra
   sayısını ve `affected_target_rows / target.comparable_rows` oranını
   raporun coverage'ından al. Birden fazla yönde aynı holdout satırı
   olabilir; yön adetlerini toplayıp toplam tekil satır diye sunma.
   'Artık gözlenmiyor' projeksiyon sonucudur, eğitim geçmişi hakkında
   iddia değildir.
5. Kullanıcının özgün raporlara dönebilmesi için her yön ve grup durumu
   başına en çok 10 temsilci; sıralama girdi hash'ine göre ama çıktıda
   sadece ilgili baseline/candidate finding fingerprint'i ve gözlenen
   adetler. Toplamlar kısaltılmaz. Diğer semantik kural adaptörleri,
   özellikle near-duplicate karşılaştırması, kapsam dışı.

## Çıktı ve Mimari

- Yeni çıktı ailesi: `schema_version: "1.0"`, `report_type: "comparison"`,
  `tool`, `comparison` (`input_type`, baseline ve candidate başına
  yalnız `schema_version` ve `tool.version`), `summary`, `changes`.
  `summary` kayıtların tür/durum adetlerini tutar. `changes` yalnız
  kullanılan satır türlerini içerir: `artifact`, `measurement`,
  `rule_observation`, `split_pair`. Ölçüm satırları anahtar, birim,
  `baseline`, `candidate`, `delta` (yoksa null), `status` ve sıralı
  `reasons` içerir. Split satırı iki gözlenen kapsamı, doğrulanmış
  farkları ve sınırlı temsilcileri taşır. Terminal aynı modeli render eder.
- Profil durumları: `comparable` (aritmetik fark var), `same` ve
  `different` (fingerprint), `baseline_only`, `candidate_only`,
  `not_comparable`. Sınırlama nedenleri sabit kodlar olmalı:
  `role_mismatch`, `method_mismatch`, `unit_mismatch`,
  `parameters_mismatch`, `fingerprint_basis_mismatch`,
  `incomplete_coverage`, `missing_value`. Herhangi biri varsa
  sayısal delta null. Scan durumlarının karşılığı genel adetler için
  `observed_only`; yönler için `comparable` veya `not_comparable`.
- Sıra sabit: artifact/ölçüm için path, ölçüm ID, kanonik scope, alt alan;
  rule ve yönler için rule ID ve yön anahtarı. Sıralama, serde ve
  sonuç hesapları diskten ve argument parser'dan bağımsızdır.
  Timestamp, girdi rapor dosya yolu, ham metin/seçenek/etiket, orijinal
  mesaj veya evidence kopyalama yok. Mutlak yol, disk harfi, boş veya
  `.`/`..` yol bileşeni ve kontrol karakteri olan artifact yollarını
  reddet; rapordaki yolları hiçbir zaman disk üzerinde açma. Aynı girdiler ve
  EvalProof sürümüyle çıktı deterministik olmalıdır.
- CLI I/O ve exit kodlarına, model kıyaslama ve karşılaştırılabilirliğe,
  renderer ise sunuma sahip. `ProjectIndex`, mevcut rule'lar, mevcut
  scan/profile şemaları ve desktop worker'a dokunma. B'de yalnız tek exact
  adaptörü var; registry veya yeni eklenti arayüzü ekleme.
- Özellik onaylanınca sözleşmeler ilgili CLI ve JSON belgelerine taşınır.
  Bu dosya tasarım ve uygulama sırası olarak kalır.

## Kabul Testleri

- A: Gerçek `profile` çıktılarıyla 100 satırda 5 duplicate (5%) ve 120
  satırda 9 duplicate (7,5%) karşılaştırılır: +20 satır ve +2,5 yüzde
  puanı, paydalar 100/120. Tek taraflı artifact, değişen yöntem/alan
  seçimi, sıfır payda, kısmi indeks ve null ayrı doğrulanır. Farklı kökler
  eşleşmeyi, sıra/timestamp sonucu değiştirmez.
- B: Aynı girdiyi farklı satırlara taşı; grup hâlâ aynı. İkinci çift
  aynı holdout satırını etkiliyorsa yönler ayrı kalır. Yeni hash, artık
  gözlenmeyen hash, değişen grup büyüklüğü, eksik split, kural seçimi
  farkı, değişen `model_inputs`, eksik grup kanıtı ve kesilmiş örnekler
  için pozitif/negatif fixture'lar. Kapsam değişimi düzeltme sayılmamalı.
- Ortak: Karışık tip, eski/desteklenmeyen zarf, bozuk JSON, duplicate
  key, aşırı boyut, çıktı/girdi çakışması ve yazma hatası. Kategorik opt-in
  değeri ile evidence içine yerleştirilen sentetik hassas metin çıktıya
  taşınmaz. Büyük fixture testi sınırda okuma ve doğrusal ölçeklenmeyi
  gözler; ham dataset okunduğuna dair hiçbir çağrı olmamalı.
- Her dilimde tam pytest ve temiz wheel üzerinde CLI smoke. GUI ile
  mevcut scan/export davranışı regresyon kontrolünden geçer. Gerçek
  dataset veya rapor depoya girmez; push bu planın parçası değildir.

## A Doğrulama Kaydı

[Resmi SQuAD kaynaklarından](https://rajpurkar.github.io/SQuAD-explorer/)
1.1 ve 2.0'ın iki yayımlanmış train/dev bölümü tam olarak okundu.
Her soru, aynı göreli dosya adlarıyla (`train.jsonl` ve
`validation.jsonl`) bir satıra dönüştürüldü: `id`, `question`
ve kaynakta boş olmayan `answers` listesi varsa `answer`.
Pasaj, başlık ve başka kaynak alanları bu soru projeksiyonuna dahil
değil. Bu yüzden fingerprint ve exact duplicate oranı kaynak JSON'un
değil projeksiyonun ölçümüdür. Ham kayıtlar ve raporlar depoya alınmadı.

| Split | Satır 1.1 -> 2.0 | `answer` alanı 1.1 -> 2.0 | Soru uzunluğu p95 |
| --- | ---: | ---: | ---: |
| Train | 87.599 -> 130.319 (+42.720) | %100 -> %66,62 (-33,38 yüzde puanı) | 98 -> 96 |
| Dev | 10.570 -> 11.873 (+1.303) | %100 -> %49,93 (-50,07 yüzde puanı) | 99 -> 98 |

Satır ve cevap alanı paydaları kaynak JSON'dan bağımsız olarak
sayıldı. Her iki sürümde kapsam tamdı. Cevap alanı farkı v2.0'ın
cevapsız sorularını yansıtır; kalite hatası veya çıkış kodu üretmez.
Aynı iki profilin stdout karşılaştırması byte düzeyinde tekrarlandı;
dosyaya yazılan JSON aynı karşılaştırmayı taşıdı.

## B Doğrulama Kaydı

A'daki resmî SQuAD sürümlerinin tam train ve dev bölümleri tekrar
taranarak `question` seçildi. `train -> validation` yönünde
etkilenen satırlar 1.1'de 6 / 10.570, 2.0'da 7 / 11.873:
4 yeni grup, 3 artık gözlenmeyen grup, 3 korunan grup ve hiçbir
korunan grupta etki değişikliği yok. Soru metinlerinin bağımsız
kesim ve çokluk sayımı tüm bu sonuçları doğruladı. Public test
bölümü taranmadığından iki test yönünde fark üretilmedi.
Bu bir soru metni karşılaştırmasıdır; pasajlar ve eğitim geçmişi
hakkında sızıntı iddiası değildir. Aynı girdilerle JSON byte
düzeyinde aynı kaldı.
