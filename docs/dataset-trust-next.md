# EvalProof geliştirme planı: eğitim öncesi veri ve split güvenilirliği

10 Aralık 2026 · Araştırma ve uygulama sırası · Hedef modu için başlangıç belgesi

Kullanıcının vereceği karar şu: “Bu split'lerle eğitime başlayabilir miyim, hangi satırları tekrar incelemeliyim ve tarama bunun ne kadarını doğruladı?” İlk teslim, aynı model girdisinin split'ler arasında tekrarını ölçer. Bunu aynı kaynaktan türetilmiş örnekler, eğitim hedeflerinin tutarlılığı, büyük veri performansı ve en son yerel arayüz izler. Aşağıdaki eşikler önerilen kabul ölçütleridir. Tamamlanmış sürümlerin kaydı [ROADMAP.md](../ROADMAP.md) içindedir.

## 1. Başlangıç kanıtı

- İncelenen taban `4ce4bb7`. Çalışma ağacında `cli.py`, `project_index.py` ve `similarity.py` üzerinde önceki JSONL bellek değişiklikleri var. İlk uygulama adımında diff'i incele ve mevcut davranışı sabitle. Tarihsel sonuçları çalışma kopyasının yeniden ölçümü olarak kullanma.
- Önceki yerel tarama 207.731 train, 24.208 validation ve 23.898 test satırını okudu. Rapor sıfır normalize **tüm kayıt** eşleşmesi verdi (train içi ve train ile iki holdout arasında). Validation ile test arasındaki tekrar bu kuralın kapsamı dışında. Near-duplicate çalışması yaklaşık 9 GB çalışma belleğinde durduruldu. Exact taramanın yaklaşık 34 saniyelik süresi yalnız o koşuya ait.
- Bu araştırmada iki sentetik chat satırında yalnız `sample_id` değiştirildi. Depodaki fonksiyonlar `row_hash_equal=False` ve kullanıcı metni için `Jaccard=1.0` üretti. Near kuralı 1.0 değerini atlıyor. Ayrıca farklı dizgiler aynı shingle kümesine sahip olabilir. Dolayısıyla metin eşitliği ayrıca ölçülmeli. [Exact kural](../evalproof/rules/train_eval_overlap.py), [near kuralı](../evalproof/rules/train_eval_near_duplicate.py)
- Dosya başına indekslenen/reddedilen satırlar, truncation ve role uyan rule ID'leri raporda zaten mevcut. Eksik bilgi, belirli bir karşılaştırmaya fiilen kaç satırın katıldığı. Profil alan kapsaması ve uzunluk dağılımları da mevcut. [Raporlama](../evalproof/reporting.py), [profil ölçümleri](../evalproof/profiling.py)

## 2. Araştırmadan çıkan ürün kararları

| Kaynak ve gözlem | EvalProof için sonuç | Entegrasyon kararı |
| --- | --- | --- |
| Deepchecks ortak train/test örneklerini ve etkilenen test oranını ölçüyor. [Train Test Samples Mix](https://docs.deepchecks.com/0.17/tabular/auto_checks/train_test_validation/plot_train_test_samples_mix.html) | Salt overlap yüzdesi kolayca ikame edilir. Chat rolleri, koşullandırıcı politika ve gerçek payda sonuçla birlikte görünürse mühendis bulguyu açıklayabilir. | Kendi indeksimizde uygula. Tabular veriye dönüşüm veya Deepchecks çalışma zamanı gerekmiyor. |
| Grup bazlı doğrulama, bir gruba ait örnekleri aynı fold'da tutabiliyor. [GroupKFold](https://scikit-learn.org/stable/modules/generated/sklearn.model_selection.GroupKFold.html) | Aynı belgeden üretilen iki farklı soru exact ve near taramalarını geçebilir. Dataset hazırlayan kişinin grup izolasyonu sözünü sınamak somut bir ek değer. | Açık üst-kaynak anahtarı üzerinden join yeterli. scikit-learn bağımlılığı gerekmiyor. |
| Cleanlab etiket sorunlarını araştırırken model tahmin olasılıklarını da kullanıyor. [Sınıflandırma iş akışı](https://docs.cleanlab.ai/stable/tutorials/indepth_overview.html) | Binary eğitimde aynı girdiye iki farklı hedef atanması doğrudan gözlenebilir. Hangisinin doğru olduğunu kaynaktan doğrulamak gerekir. | Var olan label tutarlılığı kuralının yardımcılarını kullan. Eğitim kapsamını tek etiketli görev sözleşmesiyle aç. |
| TFDV özellik istatistikleri, şema ve dağılım analizi sunuyor. [TFDV](https://www.tensorflow.org/tfx/data_validation/get_started) | Alan bazlı başka bir genel dashboard'un getirisi düşük. Daha değerli görünüm, kaynak bazında *kaç holdout örneğinin etkilendiği*. | Payda ve kaynak kapsaması ölçülebiliyorsa mevcut profile ölçümlerinden üret. Önce toplam sonucu teslim et. |
| TRL'de assistant-only ve completion-only loss farklı hedef popülasyonlarını seçiyor. [SFT Trainer](https://huggingface.co/docs/trl/sft_trainer) | Ham metin uzunluğundan “eğitim sinyali kayboldu” sonucu çıkarmak yanıltıcı. Hazır tokenized SFT çıktılarında tüm hedeflerin maskelenmesi daha güçlü bir gözlem. | Koşullu aday. İki gerçek export'ta hizalı token/label dizileri, ignore index ve shift sözleşmesi doğrulanırsa prototiple. Binary sınıflandırıcıya genelleme. |
| DataTrove imza, bucket, cluster ve filtreleme işini aşamalara bölüyor. [MinHash örneği](https://github.com/huggingface/datatrove/blob/main/examples/minhash_deduplication_jobs.py) | Aday üretimi ve kesin benzerlik doğrulamasını ayrı ölçebiliriz. Bu çalışma yerel diskte yapılabilir. | Önce mevcut motorla sonuç eşliği ara. DataTrove'u eklemek imza, segmentasyon ve eşik davranışının yeniden kalibrasyonunu gerektirir. |

Farklılaşma hipotezi, dataset hazırlayan kişinin bir bulgudan kaynak satıra gidip split'i düzeltebilmesi ve tekrar tarayarak kaç holdout örneğinin kurtarıldığını ölçebilmesi. Bunu kullanım testiyle sınayacağız: bir kullanıcıya bilinen sızıntılı fixture ve rapor ver. Yardımsız doğru satırları bulmasını, doğru split oranını açıklamasını ve düzeltilmiş kopyayı yeniden doğrulamasını gözle. Gerçek kullanıcıyla denenene kadar benimsenme bir hipotez olarak kalır.

## 3. Uygulama dilimleri

### A. Girdi düzeyinde exact overlap ve kapsam

1. Artifact yapılandırmasına isteğe bağlı, açık bir girdi tanımı tasarla. İlk biçimler sıralı üst seviye metin alanları ve açık rol seçimine sahip sıralı chat mesajlarıdır. Her iki split aynı mantıksal alanlara bağlanmalı. Sistem politikası, geçmiş veya bağlam modele veriliyorsa kimliğe dahil edilmeli. Fiziksel alan isimleri farklıysa aynı mantıksal slotlara açık eşleme gerekir. Eğitim ön işlemesi bilinmiyorsa rapor yalnızca “seçili alanlar eşleşiyor” iddiasında bulunur.
2. Alan sınırları, rol ve sıra korunarak kanonik yapı hash'lenir. Harf büyüklüğü, noktalama, iç boşluk ve kod girintisi korunur. Yapısal olarak farklı girdiler düz metin birleştirmesiyle eşitlenmemeli. Eksik, boş veya desteklenmeyen satır ayrı sayılır. ID ve etiket yalnızca gerçekten model girdisi olarak açıkça seçilmişse kimliği etkiler. Ham metin evidence'a girmez.
3. Train–validation, train–test, validation–test çiftlerini açık split atamasıyla üret. Aynı split'in shard'ları arasında split ihlali üretme. Test öncelikli hedef, train–validation çiftinde validation hedeftir. Tam kayıt kuralının mevcut anlamını koru. Örtüşen kanıtların toplam etkisinde aynı hedef satırı bir kez say.
4. Her çift için karşılaştırılabilir hedef satırı, etkilenen benzersiz hedef satırı, toplam hedef satırı ve atlama nedenlerini ver. Örnek: 100 test satırının 80'i karşılaştırılabilir, bir test satırı train'de 40 kez mevcut. Sonuç 1/80 ve kapsama 80/100. Payda sıfırsa oran tanımsız. Her grup için toplam sayıyla birlikte deterministik, sınırlı dosya/satır örneği ver.
5. `ProjectIndex` gözlemleri çıkarır, kural findings üretir, CLI ve JSON aynı kapsam bilgisini okur. Kural uygulandı, kısmi, uygulanamaz ve hata durumlarını gerçek yürütme noktasında kaydet. Kapanmış similarity ve eksik ikinci split için sebep göster. Üst süreç kesildiğinde yalnızca başarıyla kapanan rapor tamamlanmış sayılır.

**Kabul:** Farklı ID/aynı girdi yakalanır. Farklı politika ve rol sırası korunur. 40×1 örneği doğru pay verir. Eksik alan, shard, boş split ve ters dosya sırası test edilir. Önceki CI varsayılanı korunur. İlk hedef veri setinde eğitim alanları doğrulanmadan model düzeyinde sızıntı iddia edilmez.

### B. İki yeni eğitim öncesi karar

| İş | Uygulama ve maliyet | Kabul ve sınır |
| --- | --- | --- |
| Üst-kaynak sızıntısı | A'daki split çiftlerini kullan. Kullanıcı “bu alan split'ler arasında ayrık olmalı” diye belirtir. İlk kapsam scalar belge, konuşma veya augmentation ailesi anahtarı. Düşük uygulama maliyeti, doğru alan seçimi kritik. | Farklı metin/aynı belge yakalanır, aynı split içinde iki tur serbesttir. Aynı platform veya veri sağlayıcısı varsayılan grup olamaz. Boş anahtar kapsama eksiğidir. Ham grup değeri yerine hash ve satır örnekleri ver. Öneri grubu birlikte yeniden bölmektir. |
| Eğitim hedefi çelişkisi | A'daki girdi kimliğine açık, tek etiketli hedef bağla. Eğitimde aynı girdi grubundaki farklı etiketleri say. Orta maliyet. [Mevcut kural](../evalproof/rules/label_inconsistency.py) | Aynı politika/girdiyle ALLOW ve BLOCK çelişki üretir. Farklı politika, serbest yanıt ve çoklu geçerli hedef ayrı fixture'larda doğrulanır. Bulgudan doğru etikete karar verilmez. |

Önce anahtarı doğrulanmış en az bir veri setinde üst-kaynak kontrolünü dene. Kullanılabilir anahtar yoksa bu adımı koşullu bırakıp etiket çelişkisine geç. Kaynak bazlı döküm ancak yeterli kapsama ve açık kategori bağıyla sunulur. Otomatik silme, genel kalite puanı ve tahmine dayalı yanlış etiket tespiti bu planın dışında.

### C. Ölçek ve doğruluk deneyleri

1. Önce aynı makinede sabit seed ile iki iş yükü hazırla. Biri çeşitli metinler içersin, diğeri yoğun şablon tekrarları, kısa girdiler ve çok sık bir grubu içersin. Küçük veri üzerinde tüm çiftlerin exact Jaccard sonucunu referans olarak hesapla. 100 bin ve 250 bin satırda ayrı süreçlerde exact-only, cross-split near ve train-içi near çalıştır. Gerçek 255.837 satırlık dosyalar yalnızca yerel son doğrulamada kullanılır.
2. Her koşuda sürüm, Python, makine RAM'i, ayarlar, süre, **tepe** süreç belleği, geçici disk tepe kullanımı, imza/adayı doğrulama süreleri, aday sayısı ve atlanan bucket büyüklüklerini kaydet. Üç tekrarda medyan süre ve en yüksek belleği kullan. Önceki 9 GB gözlemi örneklenmiş çalışma kümesidir.
3. [SimilarityIndex](../evalproof/similarity.py) metni, shingle kümelerini, imzaları ve bucket üyelerini tutuyor. `find_all_pairs` aday çiftlerini global bir sette biriktiriyor ve büyüklüğü 100'ü aşan bucket'ları geçiyor. Önce yalnız istenen split çiftlerini üret, adayları hedef satır bazında tekilleştir ve bulgu kanıtlarını sınırlı topla. Train-içi modunu ayrıca ölç. Bu yaklaşımın referans sonuçlarla eşliğini kontrol et.
4. Tepe bellek hâlâ yüksekse yerel geçici SQLite ile disk destekli bucket üyeliği ve benzersiz çift anahtarlarını dene. JSONL için satır offset'inden tekrar okuma ile kompakt shingle saklamayı süre/disk açısından karşılaştır. Formatlar farklı erişim maliyetine sahip. Yoğun bucket için kontrollü disk işleme veya açık kısmi kapsam gerekir. İptal ve disk dolması testinde geçici durum temizlenmeli. [SQLite](https://docs.python.org/3/library/sqlite3.html)
5. Kod incelemesinde ayrıca iki dar risk var. Tüm kayıt overlap kuralı çok tekrarlanan hash'te train×eval kadar finding üretebiliyor. Mevcut JSONL byte denetiminde UTF-8 chunk sınırına taşan dizilerin offset'i ve BOM sonrası hatalar tek parça decoder ile karşılaştırılmalı. İlkini çıktı hacmiyle ölç, ikincisini sınır fixture'larıyla doğrula. Mevcut JSON sözleşmesini etkileyen gruplamayı ayrıca sürümle.

**Önerilen yerel hedef:** Aynı 250 bin satırlık yükte 4 GiB tepe süreç belleği içinde tam koşu. Başlangıç ölçümünde donanımı kaydet. Sonuç eşliği, sessiz atlama olmaması ve hassasiyet öncelikli. Küçük referansta precision ve recall pay/payda olarak raporlanır. Mevcut yaklaşık yöntemle aynı seed ve eşikte yakalanan gerçek çiftlerde kayıp kabul edilmez. LSH'nin eksiksiz tüm-çift garantisi olmadığı kapsama yazılır. Performans sayıları doğrulanana kadar ürün taahhüdü değildir.

### D. Son teslim: küçük yerel arayüz

**Seçim:** İlk prototip için Tkinter/ttk. Python masaüstünde yerel dosya ve klasör seçicileri sunuyor. Bu makinede Tk 8.6 ve SQLite 3.50.4 import edildi. Diğer kurulumlarda Tk bulunabilirliğini paket smoke testinde doğrula. [Python dosya diyalogları](https://docs.python.org/3/library/dialog.html)

- Ana ekran bir seçim çubuğu, dosya/split/alan eşleme tablosu ve tarama düğmesinden oluşur. Klasör modu mevcut discovery ve config'i kullanır. Dosya modu aynı dataset kökü altındaki bir veya daha fazla gerçek yolu seçer. Seçilen yolları tam bir allowlist olarak scan'e geçir. Mevcut CLI dizin bekliyor ve include desenleri glob kabul ediyor. Ada göre glob oluşturmak, kardeş dosyaları yanlışlıkla kapsayabilir. Ortak tarama girişine literal dosya seçimi ekle ve her girişte aynı kuralları kullan.
- Kontrol adları ve açıklamaları registry'den gelsin. Bir arka plan süreci taramayı çalıştırsın. Aşama adı ve tamamlanan dosyaları göster. Kullanıcı iptal edebilsin. Her çalıştırma ayrı rapor yoluna yazılsın. Exit 1 bulgulu tamamlanmadır. İptal ve hata durumunda önceki rapor yeni sonuca dönüşmemeli.
- Sonuç ekranı split çifti, etkilenen satır/payda, kapsam ve ilk kanıt konumlarını gösterir. JSON dışa aktarılabilir. Klasör içeriği yerelde kalır. Klavye ile seçim, yeniden çalıştırma, uzun yollar ve dar pencere test edilir.
- Kabul senaryosu: temiz kurulu pakette klasör seç, sonra Türkçe karakter ve köşeli parantez içeren tek dosya seç. Kardeş dosyanın açılmadığını doğrula. Aynı seçim ve config ile CLI/GUI raporlarının zaman ve çıktı konumu dışında aynı olduğunu test et. Tek dosyada split karşılaştırması “ikinci split eksik” göstermeli.

## 4. Hedef modu için yürütme kaydı

| Sıra | İş | Tamamlanma kanıtı | Durum |
| --- | --- | --- | --- |
| 0 | Çalışma ağacını ve başlangıç ölçümlerini doğrula | Mevcut test sonucu, eski/yeni diff ayrımı, küçük oracle ve benchmark kaydı | Doğrulandı |
| 1 | A: girdi kimliği, split etkisi ve kapsam | Sentetik altın fixture, gerçek veri üzerinde alan tanımı ve paydalı rapor | Doğrulandı |
| 2 | B: açık grup izolasyonu ve eğitim etiketi tutarlılığı | Her biri için pozitif, negatif ve çekimser örnek, kalibrasyon sonucu | Doğrulandı |
| 3 | C: near-duplicate ölçeklendirmesi | Önce/sonra süre, tepe RAM, disk, kalite ölçümleri ve tam yerel tarama | Doğrulandı |
| 4 | D: yerel dosya/klasör arayüzü | Kurulu pakette uçtan uca kullanım, CLI eşliği, iptal ve tek dosya testi | Doğrulandı |

Her dilimde ilgili mevcut sözleşmeyi güncelle, odaklı testleri ve tam pytest paketini çalıştır. Durumu ancak ölçülen kanıtla değiştir. Yerel commit'e yalnız o dilimin değişikliklerini al. Özel veri, geçici indeks ve tarama raporları repo dışında kalır. Başarı ölçütü, kullanıcının temiz, etkilenmiş ve kapsamı eksik bir split'i hem CLI hem arayüzde doğru ayırt edebilmesidir.

### Başlangıç ölçümü

- Yerel dal `feat/dataset-trust-next`. Başlangıçta plandan önceki üç kaynak diff'i, JSONL satır akışı ve seçili kurallar için düşük bellekli indekslemeydi. Bu değişiklikler UTF-8 offset düzeltmesi ve regresyon testleriyle birlikte başlangıç commit'ine alındı.
- Windows, Python 3.14.3, 12 mantıksal işlemci, 15,7 GiB fiziksel RAM. [Benchmark](../tests/dataset_trust_benchmark.py) seed 42 ile temiz süreçlerde çalışır. Başlangıç oracle'ında Jaccard >= 0.85 için precision 2/2 ve recall 2/2 ölçüldü. Bu küçük fixture yoğun bucket için bir recall garantisi vermez.
- Mevcut çalışma kopyasında 100.000 çeşitli satırla ilk tek koşu exact-only 1,14 s / 68,3 MiB ve cross-split near 47,12 s / 1.425,3 MiB ölçüldü. Yoğun 1.000 satırlık smoke exact 0,25 s / 23,8 MiB, cross 0,74 s / 37,8 MiB, train 0,66 s / 34,4 MiB. Tam matris ve tekrarlar C'nin ölçüm kaydına aittir.
- Başlangıç test sonucu 471 geçti, 2 atlandı. Byte sınır testleri eklendikten sonra 473 geçti, 2 atlandı. Eski gerçek dataset ZIP arşivinde bulundu. Üç split doğrulamalar için geçici dizine çıkarıldı.

### Girdi eşleşmesi doğrulaması

- `contamination.split_input_overlap` yalnız açık split ve girdi eşlemesine göre çalışır. Tam test sonucu 476 geçti, 2 atlandı. Sentetik örnekte farklı ID'ler altında 40 train eşleşmesi tek bir test satırını etkiledi. Değişen politika, mesaj sırası ve girinti ayrı girdiler olarak kaldı.
- Yerel arşivde `messages` içindeki `system` ve `user` alanları seçildi. 255.837 satırın tamamı karşılaştırılabildi. Sonuç train–validation 0/24.208, train–test 0/23.898, validation–test 0/23.898. 43,91 saniye ve sıfır diagnostic. Bu oranlar seçili alanlar için geçerli. Eğitimdeki dönüştürme kodunun aynı girdiyi kullandığı ayrıca doğrulanmadı.

### Kaynak grubu ve etiket doğrulaması

- 32 yerleşik kuralın kanıt matrisi dahil 478 test geçti, 2 atlandı. Farklı metinle aynı gruba bağlı satırlar split'ler arasında yakalandı. Aynı girdi ve politika için çelişkili sınıf etiketleri bulundu. Farklı politikalar, çoklu hedefler ve sözlük dışı hedefler aynı çelişkiye katılmadı.
- Gerçek arşivde `metadata.split_group_id` tüm 255.837 satırda karşılaştırıldı ve üç split çiftinde de ortak grup çıkmadı. Eğitimde `metadata.canonical_action` sözlüğü olarak `ALLOW` ve `BLOCK` seçildi. 207.731 train satırının tamamı kapsandı ve aynı `system + user` girdisinde etiket çelişkisi çıkmadı. İki kontrol birlikte 45,55 saniye sürdü ve diagnostic üretmedi. Grup sonucu bu alanın tanımladığı grup kimliğine bağlıdır.

### Near-duplicate motoru doğrulaması

- İmzalar kompakt byte dizileri olarak saklanıyor. Adaylar tek satır için toplanıp tekilleştiriliyor. Rule'lar rol kapsamını belirtiyor ve yalnız sınırlı sayıda örnek kanıtı bellekte tutuyor. Shingle sayıları, Jaccard eşiğine ulaşması imkansız çiftleri belirliyor.
- 17 mevcut doğruluk fixture'ında bulgular, diagnostics, özetler ve exit code'lar başlangıç koduyla birebir aynı. Yeni testler paketlenmiş imza eşliğini, farklı rollerin aday kapsamını ve yoğun grup atlamasının JSON'a yansımasını doğruluyor. Tam paket 483 geçti, 2 atlandı.
- İlk 250.000 çeşitli satırlık cross-split koşusu 117,15 saniye ve 792,5 MiB tepe bellekle tamamlandı. İlk gerçek cross-split denemesi ise 916,8 MiB'de kaldı ve beş dakikalık benchmark sınırını aştı. Bu iki ölçüm sonraki Jaccard üst sınırı optimizasyonundan öncedir.
- Eski tüm kayıt kuralı için 80 train ve 80 test kopyası 6.400 bulgu ve yaklaşık 7,5 MB JSON üretti. Bunun eşleşme gruplarına geçmesi eski finding sözleşmesini etkiler ve ayrı bir sözleşme değişikliği gerektirir.

Son sürümle ayrı süreçlerde gerçek arşivin 255.837 satırı okundu. Sonuçlar
metin benzerliğini kullanan kurallara aittir. Her iki kural da yoğun
bucket atlamaları nedeniyle kısmi kapsam bildirdi.

| Gerçek veri koşusu | Süre (s) | Tepe bellek (MiB) | Geçici disk (MiB) | İmza / Jaccard (s) | Aday çift | Atlanan bucket | Bulgu |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Train ile holdout | 294.70 | 928.0 | 8.97 | 54.70 / 19.27 | 2.439.651 | 1.242 | 3.879 |
| Train içi | 494.08 | 930.5 | 0.04 | 54.46 / 47.86 | 6.079.578 | 1.255 | 1 gruplanmış |

Başlangıç sütunu `8eb2fbc` üzerinde bir koşuyu gösterir. Son sütunlar
optimize sürümün üç tekrarındaki medyan süreleri ve en yüksek bellek/disk
değerlerini gösterir. Her senaryo kendi Python sürecinde çalıştı. Süreler bu
Windows makinesine aittir. 12 başlangıç koşusu ve 36 optimize koşunun tamamı
bitirildi. Her senaryoda bulgu SHA-256 değerleri iki sürümde eşleşti ve üç
optimize tekrarda kapsam bilgisi aynı kaldı. Tüm optimize tepe bellek
değerleri 4 GiB sınırının altında.

| Satır | Veri | Kontrol | Başlangıç s / MiB | Son s / MiB | Disk MiB | İmza / Jaccard s | Aday / atlanan bucket |
| ---: | --- | --- | ---: | ---: | ---: | ---: | ---: |
| 100.000 | Çeşitli | Exact | 1.30 / 70.4 | 1.30 / 71.5 | 0.00 | 0.00 / 0.00 | 0 / 0 |
| 100.000 | Çeşitli | Cross-split near | 49.51 / 1426.3 | 14.65 / 376.4 | 0.00 | 8.35 / 0.00 | 2595 / 0 |
| 100.000 | Çeşitli | Train içi near | 49.90 / 1427.5 | 14.01 / 376.5 | 0.00 | 7.95 / 0.01 | 5361 / 0 |
| 100.000 | Yoğun | Exact | 1.30 / 71.8 | 1.38 / 71.1 | 0.00 | 0.00 / 0.00 | 0 / 0 |
| 100.000 | Yoğun | Cross-split near | 43.18 / 923.3 | 6.25 / 217.1 | 0.01 | 1.94 / 0.00 | 116 / 472 |
| 100.000 | Yoğun | Train içi near | 48.32 / 924.2 | 5.99 / 215.8 | 0.01 | 1.91 / 0.00 | 223 / 472 |
| 250.000 | Çeşitli | Exact | 3.16 / 135.8 | 3.00 / 135.5 | 0.00 | 0.00 / 0.00 | 0 / 0 |
| 250.000 | Çeşitli | Cross-split near | 128.08 / 3481.0 | 34.09 / 828.8 | 0.00 | 19.42 / 0.02 | 13100 / 1 |
| 250.000 | Çeşitli | Train içi near | 154.66 / 3481.7 | 35.29 / 827.2 | 0.00 | 20.09 / 0.04 | 25964 / 1 |
| 250.000 | Yoğun | Exact | 3.40 / 136.7 | 3.16 / 135.3 | 0.00 | 0.00 / 0.00 | 0 / 0 |
| 250.000 | Yoğun | Cross-split near | 119.69 / 2207.1 | 14.33 / 487.0 | 0.01 | 4.50 / 0.00 | 587 / 472 |
| 250.000 | Yoğun | Train içi near | 118.00 / 2206.6 | 14.34 / 485.0 | 0.01 | 4.56 / 0.00 | 1390 / 472 |

Tekrar için `python tests/dataset_trust_benchmark.py --repeats 3` kullanılır.
`--checkout` kaynak snapshot'ını, `--real-root` yerel gerçek tarama kökünü
seçer. Benchmark ölçümü için `psutil` gerekir.

### Masaüstü doğrulaması

- `evalproof gui` klasör veya literal dosya seçimi alır. Ortak CLI işlemi arka planda çalışır ve tamamlanan dosyaları gösterir. Sonuç, split etkisini, kapsamı ve ilk bulgu konumlarını gösterir.
- Yerel Tk testinde klasör seçildi, split ve girdi eşlemeleri yapıldı, kural seçildi, exit 1 sonucu açıldı ve JSON dışa aktarıldı. Ardından bir tarama iptal edildi ve eski rapor yeni sonuç olarak gösterilmedi. Dar pencerede ilk bulgu satırının görünür olduğu doğrulandı.
- Türkçe karakter ve köşeli parantez içeren tek dosya yolunda CLI ile arka plan süreci aynı raporu verdi. Kardeş dosya indekslenmedi. Temiz wheel, checkout dışında normal kurulumla CLI ve Tk taramasını tamamladı. Release ölçek testi açıkken 487 test geçti, 1 test atlandı.
- PyArrow 25.0.1 kullanılan ayrı temiz kurulumda Parquet smoke geçti. Bu ortamda release ölçek testi açık olan tam paket 519/519 geçti. Dar pencerede klavye ile kural seçimi ve ilk bulgunun görünürlüğü ayrıca kontrol edildi.
