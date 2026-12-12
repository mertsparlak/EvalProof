---
title: "EvalProof template-aware near-duplicate incelemesi"
date: 2026-12-10
artifact_contract: ce-unified-plan/v1
product_contract_source: near-duplicate-sample-audit
execution: code
---

# EvalProof template-aware near-duplicate incelemesi

## Goal Capsule

Train ve holdout arasındaki metin benzerliğinin hangi kısmının ortak şablondan geldiğini göster. İçerik tekrarına dair somut kanıtı koru ve kısmi taramayı raporla. İlk uygulama yerel ölçüm ve açık opt-in ile doğrulanır. Varsayılan eşik ve CI politikasını değiştirmek, bağımsız doğrulama kapısı ve ayrı ürün kararı gerektirir.

## Product Contract

- **R1. Üç sonuç.** Her holdout finding'inde `content_overlap_candidate`, `shared_template` veya `needs_review` göster. `content_overlap_candidate` benzerliğin ayırt edici içeriğe uzandığını ifade eder. `shared_template` benzerliğin büyük kısmını açıklayan ortak bir bölüm ve farklı içerik kanıtı gerektirir. Yetersiz ya da çelişkili kanıt `needs_review` üretir.
- **R2. Denetlenebilir kanıt.** Tam metin Jaccard'ını, ortak şablon oranını, varsa kalan içerik skorunu ve karşılaştırılan içerik uzunluğunu ayrı ver. Her kategorinin temsili train satırı kendi skoruyla görünür. Ham prompt, kod, kimlik veya alıntı evidence'a girmez.
- **R3. Kapsamı koru.** İlk dilim sadece `contamination.train_eval_near_duplicate` için çalışır. Exact girdi ve kaynak grubu kuralları kendi sözleşmelerini korur. İlk dilim yeni aday bulma algoritması, otomatik veri silme, model çağrısı veya kodun davranışını yorumlayan analiz gerektirmez.
- **R4. Mevcut tüketiciler.** Opt-in kapalıyken mevcut finding sırası, fingerprint, JSON ve exit code davranışı aynı kalır. Opt-in açıkken içerik adayı `high` ve `likely`, şablon veya belirsiz sonuç `medium` ve `heuristic` olarak görünür. Mevcut severity override davranışı korunur. Varsayılan `fail_on: high` deneysel şablon/belirsiz bulgular için başarısız olmaz.

Kullanım örneği olarak iki üretim kaydının HTML kabuğu aynı ama içindeki sorular farklı olabilir. Bu çiftin raporunda şablon benzerliği görünür. Aynı hikâyeye kısa özet eklenmiş bir kopyada ayırt edici olay dizisi iki tarafta da kalır. Kod benzeri metinde tek koşulun değiştiği ve etkisinin statik metinle belirlenemediği çift gözden geçirme gerektirir.

## Planning Contract

### Gözlenen Başlangıç

- 255.837 satır üzerinde 3.879 cross-split finding yeniden üretildi. Yerel, seed 42 ile seçilmiş 50 holdout satırı 26 ortak şablon, 12 güçlü içerik adayı ve 12 belirsiz örnek olarak incelendi. 26 şablon örneğinin 22'si kod/HTML veya alıştırma kalıbındaydı. Bu sayılar tarayıcının bulduğu örnekler üzerindedir.
- 50 finding'in 455 train eşleşmesi sayıldı ve 382 görünür çiftin skoru yeniden hesaplandı. Yedi finding'de 73 eşleşme kanıt sınırının dışında kaldı. İki finding'in grup tepe skoru görünür çiftlerin dışındaydı. Aynı kaynak satırı veya split grup kimliği gözlenmedi. İçerik adayı etiketleri provenance doğrulaması taşımaz.
- [Mevcut kural](../../evalproof/rules/train_eval_near_duplicate.py) eşik üstü train adaylarını holdout satırı başına topluyor. [Benzerlik motoru](../../evalproof/similarity.py) önce MinHash/LSH adayları, sonra karakter shingle Jaccard'ı kullanıyor. Sınıflandırma adaylar üretilirken yapılmalı. Rapor için saklanan ilk 20 eşleşmeyle karar verilmesi daha iyi bir kanıtı kaçırabilir.
- [Lee ve arkadaşları](https://aclanthology.org/2022.acl-long.577/) tam örnek yakınlığını ve uzun tekrar eden alt dizileri ayrı ölçüyor. [CCNet](https://aclanthology.org/2020.lrec-1.494/) belge içinde tekrar eden bölümleri ayrıca değerlendiriyor. EvalProof için bu, tam skorun yanında ortak bölümü açıkça ölçme gerekçesi. Bu çalışmalar EvalProof'un eşiklerini doğrulamaz.

### Karar Sırası

1. **Aday üretimi.** Mevcut aday akışını ve uygulanan Jaccard eşiğini koru. Kalan metin analizi yalnızca bu adayları sınıflandırır. Exact girdi kuralı işini sürdürür. Yoğun LSH bucket veya dosya limiti nedeniyle kaçırılan adaylar önceki gibi kısmi kapsam olarak görünür.
2. **Şablon kanıtı.** Kullanıcı bir yapılandırmada karşılaştırılan içerik alanlarını açıkça seçtiğinde önce o sınırı kullan. Otomatik adayda aynı sıradaki kısa token pencerelerinin train tarafında farklı tam girdi hash'leri arasında sık tekrar ettiği uzun blokları aday şablon olarak işaretle. Bir çiftin yüksek skor alması veya tek bir eşleşmede uzun bir paragraf paylaşması yalnız başına şablon kanıtı sayılmaz.
3. **Kalan içerik.** Ortak bloklar işaretlendikten sonra iki girdinin kalan kısımlarını karşılaştır. Akış, sıra ve ayraçları koru. Kelime sırasını kaybeden tek bir Jaccard değeriyle kesin karar verme. İçerik adayı için yeterli uzunluk, sırayı koruyan ayırt edici eşleşme ve açıklanabilir skor gerekir. Tekrar eden bölümlerin dışında belirgin fark varsa ve tam benzerliği ortak blok açıklıyorsa şablon sonucu üret. Kısa, bütünüyle işaretlenmiş veya karşılaştırılamayan kayıtlar `needs_review` kalır.
4. **Kod ve yapılandırılmış içerik.** Sayıları, operatörleri, string değerlerini ve rol sınırlarını koru. Noktalama kaybeden mevcut normalize edilmiş metin tek başına bu veride karar veremez. Değişiklik, testin gerektirdiği karar için önemli olabilir ve etkisi açık değilse gözden geçirme sonucu seçilir. Kod çalıştırma ve davranış eşdeğerliği iddiası kapsam dışındadır.
5. **Gruplama.** Bütün uygun train adayları üzerinde sayaçları güncelle, sonra kanıtı sınırla. Holdout sonucu önceliği içerik adayı, belirsiz, şablon sırasındadır. Her kategorinin ilk temsilcisini saydam bir düzenle seç. Kategoriye göre ortak kanıt gücü, tam Jaccard, path ve satır numarası ile deterministik bağ çöz. Grup maksimumunu onu üreten çiftin konumundan ayırma. Mevcut toplama biçiminde path/satır önceliği bu bağı garanti etmiyor.

### İlk Deney

Bir eşik yükseltme karşılaştırması ve bir şablon ayırma karşılaştırması çalıştır. İlk hipotez için train tarafında en az 20 farklı projeksiyonda görülen 8 token'lık pencerelerden oluşan en az 16 token'lık ortak blokları işaretle. İki girdide de ayırt edici bölüm varsa ayrı benzerlik ölç. Şablon oranı, her girdi için işaretlenen pozisyon sayısının toplam pozisyon sayısına bölünmesidir. Skor bileşenlerini yüzde olarak raporla. “Yeterli içerik” ve kalan bölüm sınırlarını bu prototipte sabit bir config snapshot'ıyla bildir. 8/16/20 değerleri başlangıç hipotezidir. 50 örnekten en uygun sonucu seçtikten sonra aynı sayıları bağımsız doğrulama sonucu olarak kullanma.

İlk karşılaştırmada her tarafta en az 12 kalan sözcük token'ı iste. Kalan bölüm
skorunu sırayı koruyan eşleşen token sayısının iki dizinin toplam boyutuna
oranının iki katı olarak ölç. Şablon ayrımı için iki tarafta da en az %50
işaretli kapsam ve en çok 0,50 kalan bölüm skoru ile başla. İçerik adayı için
en az 0,85 kalan bölüm skoru ve şablon dışında en az sekiz ardışık eşleşen
token iste. Kısa veya karar açısından olası anlam değişiklikleri için
yukarıdaki çekimserlik kuralları bu eşiklerin önündedir. Sıra karşılaştırması
sınırlı boyutta yapılır. Limitin aşıldığı vakalar hesaplandığı varsayılan
bir skor yerine `needs_review` gerekçesi taşır. Bu sayıları kalibrasyon
deneyinden önce kaydet ve tutulan eşikleri bağımsız kontrol öncesi dondur.

Aday başına prompt'u tekrar parse etmek veya bütün çiftleri bellekte tutmak kabul edilmez. Mevcut düşük bellekli yolda rapor adaylarının ham metni boş olabiliyor ve indeksin normalize edilmiş metni anlamlı ayraçları kaybediyor. Girdi gözlemini kapsayan küçük, değişmez bir veri yapısı kullan. Uygulama seçenekleri indeksleme sırasında sınırlı token konumu saklamak veya JSONL satırlarına offset ile erişip bounded cache kullanmaktır. Sık blok sözlüğünü train üzerinde oluştur. Boyut sınırına ulaştığında etkilenen çiftler `needs_review` kalsın ve kısmi kapsam gösterilsin. Deneyin ölçümleri daha karmaşık bir depolama gerekçesi sunarsa ayrı karar ver.

## Implementation Units

### U1. Kalibrasyon ve Baseline

**Covers R1, R2.** Mevcut 50 satırı train/validation/test arşivine bağlı, yerel ve sürümü sabit bir kalibrasyon manifestine dönüştür. Her kayıtta bulgu parmak izi, split ve satır konumu, gözlem kategorisi, gerekçe, aday kapsamı ve bilinen sınırlamalar olsun. Seed 42, 3.879 bulgu ve `8a5ae1723bfae474d54e6ab872bba7c4aa7d784cc8606b8de9b64791fb9f6f50` finding digest'ini referans al. 73 görünmeyen çift için bilgi uydurma. Mümkünse bu 50 hedefe ait tam aday akışını kırpmadan kazan ve değişen sınıflandırmayı gerekçesiyle yeni bir sürüme yaz. Orijinal 26/12/12 sayımı denetlenebilir kalsın.

Gerçek arşiv ve audit dosyaları repo dışında kalır. Yerel test komutu audit dizinini parametreyle alır. CI'da gerçek prompt veya kayıt konumu yer almaz. Aynı davranışları zararsız sentetik fixture'larla temsil et. Örnekler aynı HTML kabuğunda farklı soru, aynı öyküye eklenen küçük giriş, kod alıştırmasında değişen operand, etiket farkı, aynı kalan içerik ve yüksek skorun kanıt sınırına takılması.

### U2. Aday Sınıflandırma ve Gruplama

**Covers R1, R2, R3.** [Near duplicate kuralına](../../evalproof/rules/train_eval_near_duplicate.py) aday akışında bir sınıflandırıcı bağla. Önce yalnızca mevcut skoru eşik olarak yükselten baseline ve şablon farkındalığı prototipini offline karşılaştır. Çıktıyı holdout satırı bazında topla. Her kategoride gerçek sayaç ve en güçlü kanıtı koru. Yedi kırpılmış vakayı simüle eden fixture ile en güçlü adayın son konumda olduğu durumda da rapora girdiğini göster. `shared_template` ve `needs_review` bir aradaysa belirsizlik görünür kalır. Kalibrasyon kapısı geçilmezse deneysel çıktı raporlanır ve ürün davranışı terfi etmez.

### U3. Opt-In ve Doğrulama

**Covers R2, R3, R4.** U2 başarılıysa `similarity.template_aware: true` ile ilk opt-in çalışmayı aç. Kural ID'si ve mevcut required JSON alanlarıyla devam et. Evidence'a yeni sınıf, kategori adetleri, her temsilcinin kendi skorları ve yöntem sürümünü ekle. [JSON rapor sözleşmesini](../05-cli-and-reports/json-report.md) ve [config sözleşmesini](../02-architecture/configuration-and-schema.md) güncelle. Legacy yol, opt-in bulunmadığında eski grouping ve fingerprint'leri üretmeye devam eder. Arayüz mevcut raporla aynı bulguları gösterir. Yeni arayüz kontrolü bu dilimin kapsamına girmez.

## Verification Contract

- **50 satır, kalibrasyon.** Önce eski ve yeni kategori geçiş tablosunu oluştur. 26 şablon örneğinin en az 21'i yüksek önemden çıkmalı ve en az 13'ü açıkça `shared_template` olmalı. 12 güçlü adayın en az 10'u içerik adayı olarak kalmalı, 12'sinin tamamı içerik adayı veya inceleme olarak görünmeli. 12 belirsiz örneğin otomatik olarak yüksek önem alması kabul edilmez. Etiket farklılığı tek başına duplicate veya etiket hatası kanıtı değildir.
- **Bağımsız kontrol.** Kalibrasyonda görülmeyen şablon veya kaynak aileleri üzerinden yeni bir örnek seç. Eşiklerin dondurulmasından sonra ikinci inceleme yap. Yeni örneklemde en az 25 şablon ve 15 güçlü içerik vakası adjudike edilmeden varsayılan CI politikasını açma. Güçlü içerik örneklerinin tamamı en azından inceleme kanalıyla görünür kalmalı, %80'i içerik adayı olarak korunmalı ve şablonların en az %80'i yüksek önemden çıkmalı. Bu örneklem hâlâ aday koşulludur. LSH'nin kaçırdıklarını ölçmek için ayrıca altın fixture'a pozitif örnek yerleştir ve küçük bir veri parçasında tüm çiftler üzerinden referans kullan.
- **Regression.** `python -m pytest -q`. Opt-in kapalıyken mevcut fixture'larda finding ve fingerprint eşliği, enabled modda deterministik kategori, çift/satır skoru bağlama, no-content fallback, sıra değişimi, ters traversal, exact kural eşliği ve varsayılan CI sonuçları test edilir. Ham içerik report'a girmemeli. Uyumsuz karakter/slot veya format profilinde kısmi kapsam test edilir.
- **Maliyet.** [Mevcut benchmark](../../tests/dataset_trust_benchmark.py) ve 255.837 satırlık yerel arşiv üzerinde aynı aday eşiğiyle ölç. Aday ve finding sayısını, kategori dağılımını, süreyi ve tepe belleği ayrı kaydet. Önerilen deneysel kapı 4 GiB tepe bellek ve mevcut cross-split medyanına göre en fazla %20 ek süre. Kapı başarısızsa varsayılan değişim açılmaz.

## Definition of Done

Opt-in davranışın CLI ve JSON üzerinden çalışması, 50 örneğin yeniden üretilebilir kalibrasyon testi olması, sentetik CI testlerinin geçmesi ve şablon/kararsız kanıtın korunması gerekir. Performans ve örneklem sonuçlarını ölçümle kaydet. Deneysel profili daha geniş kullanıma açma kararı bağımsız aile doğrulamasının sonucuna bağlıdır.

## Calibration Outcome

**İlk, özel arşiv deneyi kalibrasyon kapısından geçmedi.** Bu deneyde
tarayıcı, rapor ve CI davranışı değişmedi. Daha sonra açık girdi sınırı
doğrulanan ayrı arşivdeki sonuçlar aşağıdadır.

### Replay

Seed 42 ile seçilen 50 holdout satırı ve baseline bulgu özeti sabitlendi.
Tekrar oynatma, tarayıcının MinHash imzalarını, bucket sınırını ve Jaccard
eşiğini kullandı. Her holdout için grup toplamı, tepe skoru ve görünür
eşleşmelerin satır/skor çiftleri doğrulandı. Böylece önceki raporun
göstermediği 73 eşleşme de dahil olmak üzere 455 çift sınıflandırıldı.
Ham veri, kayıt konumları ve çift bazında ölçümler depoya eklenmedi.

Arşiv ve orijinal inceleme dosyaları hazırken checkout kökünden çalıştır:

```powershell
python -B tests/near_duplicate_calibration.py $audit
python -B tests/near_duplicate_template_experiment.py $audit --replay
```

`$audit`, `near-report.json`, `review-50.md`, `config.json` ve üç
orijinal JSONL split dosyasının bulunduğu `data/` dizinini içeren yerel
inceleme yoludur. İkinci komut, doğruladığı `panel-455.json` dosyasını
ve `template-experiment.json` sonuç dosyasını bu dizine yazar.

### Measured Results

| Profil | Şablon grubunda yüksek (26) | Doğrudan şablon (26) | Güçlü aday grubunda yüksek (12) | Güçlü aday incelemede (12) | Belirsiz grupta yüksek (12) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Mevcut tarama (0,85) | 26 | 0 | 12 | 0 | 12 |
| İlk kalan içerik profili | 2 | 0 | 6 | 6 | 1 |
| Uzun, kesintisiz eşleşmeye ayrı kredi | 2 | 0 | 7 | 5 | 1 |
| Uzun eşleşme ve en az 20 kalan sözcük | 1 | 0 | 7 | 5 | 0 |
| Kabul koşulu | En çok 5 | En az 13 | En az 10 | Kalanların tamamı | 0 |

Sadece eşiği 0,90'a çıkarmak 14 şablon vakasını yüksek bırakırken 4
güçlü adayı tamamen eliyor. 0,95, yüksek şablon vakası sayısını 3'e
indiriyor fakat 12 güçlü adaydan yalnızca 3'ünü görünür bırakıyor.

En temkinli deney şablon kaynaklı yüksek uyarıları 26'dan 1'e indirdi
(%96,2 azalma); 12 güçlü adayın tümü görünür kaldı ancak 5'i incelemeye
düştü. Şablon olarak etiketlenen holdout'ların 156 aday çiftinden 112'sinde
kalan bölüm çok kısaydı. Sadece 6 çift doğrudan şablon kanıtı üretti ve bu
holdout'larda diğer çiftler daha öncelikli bir inceleme sonucu gerektirdi.
Bu nedenle azalan uyarı sayısı, başarılı şablon ayrımı anlamına gelmez.

Sonuçlar 50 aday holdout'un kalibrasyon ölçümüdür; 3.879 bulgu için
genellenemez ve LSH'nin hiç bulmadığı çiftlerin recall'ını ölçmez.
Pilot sınıflandırma ve train destek sayımı, adaylar yeniden oynatıldıktan
sonra yaklaşık 25 saniye sürdü. Bu süre tam tarama regresyonu ölçümü
değildir; üretim maliyeti ve bağımsız aile doğrulaması yapılmadı.

Bir sonraki denemede, test edilecek içerik alanı açıkça tanımlanmış
verilerde bu sınırları ilk kanıt olarak kullan. Otomatik yolda ise tekrar
sıklığının tek başına şablon ile çoğaltılmış içerik arasında ayrım
yapmadığını test et. Belirsiz vakalar için önem politikasını değiştirerek
veya kabul koşullarını gevşeterek bu sonucu yayına alma.

### Explicit Model Input Follow-Up

Aynı 50 holdout ve 455 eşleşme, yalnızca açık `messages` listesindeki
tek `user` mesajının `content` alanıyla tekrar ölçüldü. Audit'teki 473
benzersiz kayıt (50 holdout ve 423 train satırı) bu yapıyı sağlıyor.
`system` ve `assistant` ayrı mesajlar; mevcut tarama zaten ikisini de
dışarıda bırakıyor. Arşivdeki kayıt ve metadata yapısı, `user` mesajının
içine gömülen şablon ile değişken metin için ayrı bir alan ya da konum
beyan etmiyor. Kaynak kimlikleri ve hash'ler bu sınırı göstermiyor.

| Kontrol | Sonuç |
| --- | ---: |
| Mevcut taramayla aynı metin projeksiyonu | 473/473 |
| Mevcut taramayla aynı çift Jaccard skoru | 455/455 |
| Mevcut eşikte yüksek kalan şablon vakaları | 26/26 |
| Mevcut eşikte yüksek kalan güçlü adaylar | 12/12 |
| Mevcut eşikte yüksek kalan belirsiz vakalar | 12/12 |
| Doğrudan şablon olarak ayrılan holdout | 0/26 |

Kabul koşulları geçilmedi; ürün opt-in seçeneği eklenmedi. Bu deney
yalnızca açık rol seçiminin bu arşivde ek ayırma sağlamadığını gösterir.
Gerçek şablon ve değişken girdiyi ayrı saklayan bir kaynak, bu yaklaşımı
ölçmek için gerekli yeni kanıttır. Girdi sınırını eşiklere veya örnek
etiketlerine bakarak sonradan tahmin etmek bu deneyin yerini tutmaz.

```powershell
python -B tests/near_duplicate_template_experiment.py $audit --declared-user-projection
```

Komut, doğrulanmış `panel-455.json` üzerinden çalışır ve toplu ölçümleri
`declared-user-projection.json` olarak yerel inceleme dizinine yazar.

### Public Explicit-Input Calibration

[Super-NaturalInstructions](https://aclanthology.org/2022.emnlp-main.340/)
seçildi. [Yayımlanan şema](https://github.com/allenai/natural-instructions/tree/55a365637381ce7f3748fa2eac7aef1a113bbb82#task-schema)
görev tanımını ve sabit örnekleri `Instances[].input` değerinden ayrı tutuyor.
Altı görev dosyası sabit commit ve SHA-256 ile doğrulandı. Görev kayıtları
kendi kaynak lisanslarına tabi; ham veri depoya alınmadı.

50 vakalık panel seed 42 ile oluşturuldu. 26 şablon vakası gerçek, içerikleri
farklı kaynak örneklerini aynı görev şablonuyla birleştiriyor. Kaynak metin
kontrolünde, yalnızca farklı ID ve hedef değerine rağmen aynı kaynak pasajını
taşıyan bir çift bu gruptan çıkarıldı. 12 güçlü vaka kontrollü tekrar
(aynı girdinin iki yazımı veya kısa giriş eklenmiş hali); 12 kararsız vaka
sayı değişikliği veya eksik girdi beyanı (altışar vaka). Pozitif kontroller
doğal train/eval sızıntısı iddiası değildir. Panel, eski taramanın zaten
bulduğu adaylara koşulludur; paneli kurarken 438 farklı-girdi çifti aday
olarak dönmedi ve recall hesabına alınmadı.

| Kapı | Eski çıktı | Opt-in | Sonuç |
| --- | ---: | ---: | --- |
| Yüksek önem alan şablon vakası | 26/26 | 0/26 | En çok 5; geçti |
| Doğrudan şablon olarak ayrılan | 0/26 | 26/26 | En az 13; geçti |
| İçerik adayı olarak kalan güçlü vaka | 12 yüksek | 12/12 | En az 10; geçti |
| Görünür kalan güçlü vaka | 12/12 | 12/12 | Hepsi; geçti |
| Yüksek önem alan belirsiz vaka | 12/12 | 0/12 | Sıfır; geçti |
| Raporlanan vaka | 50/50 | 50/50 | Hepsi; geçti |

Panel dışında kalan 360 değiştirilmemiş kaynak kaydındaki taramada iki mod da
88 holdout bulgusu ve 811 eşik üstü çift üretti. Opt-in modda 47 bulgu
şablon, 41 bulgu inceleme olarak kaldı. Bu ikinci çalışma kapsama kontrolüdür;
bağımsız etiketlenmiş bir doğruluk ölçümü değildir.

Aynı altı kaynaktan seed 44 ile seçilen 3.600 satırda her mod üç ayrı
işlemde ölçüldü. İki mod da aynı 997 holdout bulgusu ve 14.090 eşik üstü
eşleşmeyi korudu. Medyan süre 6,372 saniyeden 7,366 saniyeye çıktı
(%15,6 ek süre); gözlenen tepe bellek 142,74 MiB yerine 158,82 MiB oldu.
Bu yerel ölçüm farklı boyutlara ve eski özel arşive genellenemez.

Kalibrasyonu tekrar çalıştırmak için, [kaynak ağacındaki](https://github.com/allenai/natural-instructions/tree/55a365637381ce7f3748fa2eac7aef1a113bbb82/tasks)
[araçta listelenen](../../tests/public_template_calibration.py) altı
görev dosyasını depodan ayrı bir dizine al. Yerel koşu ağ bağlantısı
veya model çağrısı yapmaz:

```powershell
python -B tests/public_template_calibration.py $source --output $calibrationReport
```

Bu sonuç yalnızca [açık girdi alanı sınıflandırmasını](../02-architecture/configuration-and-schema.md#similarity-defaults)
opt-in olarak açar. Gömülü şablonları otomatik ayıklama, özel arşiv
üzerinde başarı veya varsayılan CI politikasını değiştirme kararı içermez.

### Independent Native-Split Audit

[GSM8K](https://github.com/openai/grade-school-math/tree/3101c7d5072418e28b9008a6636bde82a006892c)
üzerinde 7.473 orijinal train ve 1.319 orijinal test kaydı kullanıldı.
Split ataması ve soru metinleri değiştirilmedi; kontrollü tekrar eklenmedi.
Hedef soru `model_input.fields: [question]` olarak beyan edildi.
İki yayımlanmış render kullanıldı: [kısa soru-cevap şablonu](https://github.com/EleutherAI/lm-evaluation-harness/blob/f50cdef2834b9df0abc6cf3fdc1f52a5987aaad6/lm_eval/tasks/gsm8k/gsm8k.yaml)
zero-shot olarak ve [sekiz sabit demonstrasyonlu şablon](https://github.com/EleutherAI/lm-evaluation-harness/blob/f50cdef2834b9df0abc6cf3fdc1f52a5987aaad6/lm_eval/tasks/gsm8k/gsm8k-cot-llama.yaml)
olduğu gibi. Demonstrasyonlar yalnızca sabit prompt parçasıdır, split
satırlarına eklenmemiştir.

| Render | Holdout bulgusu | Raporlanan çift | Opt-in grup sonucu | Kapsam |
| --- | ---: | ---: | --- | --- |
| Kısa | 0 | 0 | Yok | Kısmi; 13 bucket atlandı |
| Sekiz demonstrasyonlu | 537 | 11.615 | 532 şablon, 5 inceleme, 0 içerik adayı | Kısmi; 110 bucket atlandı |

Opt-in açılıp kapatıldığında aday çiftler ve etkilenen holdout grupları
birebir aynı kaldı. Uzun render, eski modda exit 1, opt-in modda exit 0
verdi. Tek yerel koşuda uzun render süresi 20,13 saniyeden 28,44 saniyeye
çıktı; bu bir performans garantisi değildir.

Seed 42 ile tam taramada rastgele seçilen 50 şablon temsilcisi ve 5
inceleme grubunun tüm temsilcileri kaynak sorular üzerinden okundu.
Şablon grubunda 48 çift farklı problemlerdi; 2 çift aynı problem iskeletini
farklı değerler veya hedef birimle kullanıyordu (satırlar train 1.071/test 19
ve train 2.102/test 236). Birebir kopya görülmedi. İnceleme grubundaki
5 çiftin 3'ü benzer problem kurguları, 2'si farklı problemlerdi. Bu
inceleme temsilci çiftleri kapsar, gruplardaki tüm eşleşmeleri kapsamaz.

MinHash kullanılmadan 9.856.887 train/test çifti karşılaştırıldı. Girdi
metninde birebir eşleşme ve karakter trigram Jaccard `>= 0.80` çifti yoktu.
İnceleme eşiği 0,65'e indirilince dört yakın soru varyantı ortaya çıktı.
Dördünün de sabit demonstrasyonlu tam prompt skoru 0,85'in üstündeydi
ve dördü de aday akışından kayboldu:

| Train / test satırı | Soru benzerliği | Tam prompt benzerliği | Gözlenen ilişki |
| --- | ---: | ---: | --- |
| 21 / 633 | 0,78344 | 0,96165 | Pul sorusu; aynı kurgu, farklı sayılar |
| 5.163 / 603 | 0,77778 | 0,97692 | Hız ve ek seyahat süresi; farklı araç ve değerler |
| 1.315 / 603 | 0,76147 | 0,97389 | Hız ve ek seyahat süresi; farklı araç ve değerler |
| 3.727 / 825 | 0,66935 | 0,96809 | Evcil hayvan maması; aynı kurgu, farklı değerler |

Bu dört çiftte 15 veya 16 ortak LSH bandı vardı; bunların hiçbirinde
bucket 100 veya daha az üye içermiyordu. Sınıflandırıcı doğrudan
uygulandığında dördünü de `needs_review` seçti. Toplamda uzun promptta
0,85'i geçen 3.258.304 çiftten 11.615'i raporlandı. Bu sayı farkı
gerçek sızıntı sayısı değildir; ortak demonstrasyonlar tam skorları
şişirir. Metinsel referans ayrıca tüm semantik yeniden yazımları
ölçmez.

Karar: opt-in ve mevcut varsayılanlar korunur. Daha geniş kullanımdan
önce, açıkça beyan edilen girdi alanından aday üretimi ve yakın
problem varyantlarının incelemede kalması ayrı doğrulanmalıdır.

### Declared-Input Candidate Experiment

Aynı sabit GSM8K train/test dosyalarıyla, tam prompt yerine sadece
`question` alanı mevcut MinHash/LSH motoruna verildi. 64 imza, 16 bant ve
100 üyelik bucket sınırı değişmedi. Tam karakter trigram Jaccard
referansı, aynı 9.856.887 splitler arası çift üzerinde aday motorundan
bağımsız hesaplandı. Referans ve aday akışında birebir shingle setleri
yakın tekrar olarak sayılmadı.

| Soru Jaccard eşiği | Tüm-çift referansı | LSH çiftleri | Bilinen dört varyant (LSH) |
| --- | ---: | ---: | ---: |
| 0,85 | 0 | 0 | 0 |
| 0,75 | 3 | 3 | 3 |
| 0,65 | 4 | 4 | 4 |
| 0,60 | 4 | 4 | 4 |
| 0,55 | 6 | 5 | 4 |

0,65'teki dört çift üç test satırına karşılık geliyor. Dördünün mevcut
sınıflandırma sonucu `needs_review`; içerik tekrarı veya yüksek önem
olarak sunulmadı. 0,65'te başka aday olmadığı için ek ilgisiz uyarı
görülmedi. 0,65 tek başına tekrar çalıştırıldığında aynı dört eşleşme
çıktı. Girdiye dayalı MinHash/LSH deneyi yaklaşık 2,6 saniye sürdü;
önceki uzun prompt taramasındaki 110 yerine 8 büyük bucket atlandı.
Bu süre rapor yazımı dahil tam taramayla doğrudan karşılaştırılmaz.
0,55'teki iki ek referans çifti de elle okundu. Biri farklı
nesnelerle aynı basit toplama/çıkarma kurgusunu kullanıyordu ve LSH'den
geçmedi. Diğeri gruplardaki kişi sayılarını toplama kurgusunu ortak
kullanıyordu; LSH'den geçti ama önceki few-shot taramasında zaten
`needs_review` olarak görünüyordu.

Bu deney, önceki GSM8K incelemesinde bulunan dört adayı geri kazanmaya
yönelik aynı veri üzerinde doğrulamadır. 0,65 bağımsız bir precision
veya recall sonucu değildir; bu eşikten daha düşük skorlu semantik
benzerlikler hâlâ kaçabilir. Mevcut opt-in taramasının davranışı
değiştirilmedi. Bu yol ürüne alınırsa, tam prompt adaylarını başka
bir ölçüm olmadan kaldırmak yerine ayrı ve açık bir inceleme kanalı
olarak sınanmalıdır.

Tekrar çalıştırmak için [deney aracı](../../tests/gsm8k_candidate_audit.py)
orijinal iki JSONL dosyasının SHA-256 özetini doğrular ve rapora yalnızca
satır konumlarını, skorları ve toplu sayıları yazar:

```powershell
python -B tests/gsm8k_candidate_audit.py $source --output $auditReport
```

### Independent Threshold Check on AQuA-RAT

[AQuA-RAT](https://github.com/google-deepmind/AQuA/tree/26b64ed1f22208c6742f47df547dfd65088ec30d)
ham split'leri kullanıldı. Resmî test split'indeki 254 kaydın tamamı ve
97.467 orijinal train kaydından seed 42 ile seçilen 16.000 kayıt karşılaştırıldı.
Girdi, özgün soru ve seçeneklerin sırası korunarak birleştirildi.
`correct` ve `rationale` alanları karşılaştırmaya girmedi. Veri eklenmedi,
yeniden yazılmadı veya split'ler arasında taşınmadı.

Yayın koşulu önceden sabitlendi: 0,65 eşiğini geçen ilgili referans
çiftlerinin en az %90'ı yakalanmalı ve getirilen çiftlerin en az %80'i
incelemeye değer olmalı. Eşik değiştirilmedi. MinHash/LSH'den bağımsız
olarak 4.064.000 çiftte tam Jaccard hesaplandı. 0,55, yalnızca 0,65 altında
kalan örnekleri okumak için kullanılan tanı sınırıydı.

| Elle doğrulanan ilişki | 0,65 ve üstünde | 0,55 dahil, 0,65 altında |
| --- | ---: | ---: |
| Aynı problem, farklı yazım veya seçenekler | 8 | 2 |
| Aynı ayırt edici kurgunun varyantı | 9 | 7 |
| İlgisiz, ortak kalıp veya konu | 6 | 7 |
| Toplam | 23 | 16 |

LSH eşik üstündeki 23 çiftin tamamını getirdi; bu örneklemde eşik
üstü aday kaybı yoktu. İlgili çiftlerin tamamı görünür kaldı, ancak
çift düzeyindeki isabet 17/23 (%73,9) ile %80 koşulunun altında kaldı.
Altı ilgisiz çift iki test satırında toplandı. Örneğin farklı ifadelerin
birler basamağını soran kayıtlar, aynı soru cümlesini ve benzer sayısal
seçenekleri kullansa da aynı problemi ölçmüyor. 23 çiftin hiçbiri
otomatik içerik adayı veya yüksek önem almadı.

Eşik altında kalan dokuz ilgili çift içinde iki aynı problem vardı.
Örneğin aynı yaş sorusunun farklı seçenekli iki yazımı, yalnız soru
karşılaştırmasında yaklaşık 0,90 olmasına karşın tam girdide 0,647'de kaldı.
Bu kaçak LSH kaynaklı değil; birleşik girdi skoru 0,65'in altında.
0,55'in altındaki semantik tekrarlar ölçülmedi.

Karar: ayrı opt-in eklenmedi ve mevcut şablon opt-in'i değişmedi.
Bir sonraki deney, soru gövdesi, seçenekler ve anlamı değiştiren
matematiksel farkları ayrı kanıt olarak değerlendirmeli. Bu örnekleme
bakıp eşik gevşetilmeyecek.

[Deney aracı](../../tests/aqua_input_candidate_audit.py) kaynak
özetlerini ve elle incelenen çiftleri sabitler. Arşivdeki `train.json`
ve `test.json` dosyalarının içeriği değiştirilmeden, aşağıdaki komut
için yerelde `train.jsonl` ve `test.jsonl` adlarıyla kullanılabilir.
Komut önce JSON raporu yazar, ardından yayın koşulu geçilmediyse 1 döner.

```powershell
python -B tests/aqua_input_candidate_audit.py $source --output $auditReport
```

### Separate Question, Choice and Math Evidence

Aynı AQuA-RAT örnekleminde 0,65 sabit tutuldu; adaylar bu kez yalnızca
soru gövdesinden üretildi. Seçenek benzerliği, seçenek metninin birebir
eşliği ve sayı/operatör farkı ayrı kanıtlar olarak raporlandı. Eşiği geçen
adayda en az 12 sıralı ortak anlatım sözcüğü arandı. Bu ölçüm, farklı
matematiksel ifadeleri aynı kabul etmez ve denklem çözmez.

Orijinal 39 çiftin etiketleri korundu. Yeni soru referansında ilk kez
görülen dokuz çift de elle okundu; karşılaştırma etiketlenmiş 48 çiftin
birleşiminde yapıldı. 39 eşik üstü soru adayının tamamı LSH'den geçti,
ancak 12'si ortak bağlam koşulunu sağlamadı.

| Ölçüm | Birleşik girdi | Ayrı kanıt |
| --- | ---: | ---: |
| İncelemeye değer bildirilen çift | 17 | 24 |
| İlgisiz uyarı | 6 | 3 |
| Kaçan ilgili çift | 10 | 3 |
| Çift düzeyinde isabet | %73,9 | %88,9 |

İlk 39 çift tek başına ele alındığında kaçan ilgili çift sayısı 9'dan
2'ye düştü. Genişletilmiş kümede kalan üç kaçağın ikisinde soru skoru
0,65'in altındaydı; biri yeterli ortak anlatım sözcüğü içermiyordu.
Eşik üstündeki 25 ilgili referans çifti içinde 24'ü raporlandı (%96).
Kalan üç ilgisiz uyarı, benzer yönerge veya yüzde anlatımına rağmen
farklı ifadeler ya da farklı hedef değişkenler içeriyordu. Bu yüzden
bulgular kesin sızıntı olarak değil, inceleme gerektiren benzerlik olarak
sunulur.

Kabul koşulları geçildi. [Ayrı opt-in](../02-architecture/configuration-and-schema.md#similarity-defaults)
yalnızca cross-split near-duplicate kuralı için etkinleştirildi.
Mevcut şablon modu ve varsayılan tarama değişmedi. GSM8K'nın orijinal
split'leriyle ek kontrol, önceki dört varyantın tamamını üç inceleme
bulgusunda ve ek eşleşme olmadan geri verdi. AQuA-RAT sonucu aynı veri
üzerinde yöntem karşılaştırmasıdır; bağımsız eşik genelleme çalışması değildir.

[Yeniden üretim aracı](../../tests/aqua_structured_candidate_audit.py) tam
soru referansını, gerçek CLI bulgularını ve eski raporu karşılaştırır.
`$baseline`, önceki komutun koşul geçmese de yazdığı JSON rapordur:

```powershell
python -B tests/aqua_structured_candidate_audit.py $source --baseline $baseline --output $auditReport
```

### Non-Math Native Split Check: ARC-Easy

[ARC-Easy](https://huggingface.co/datasets/allenai/ai2_arc/tree/210d026faf9955653af8916fad021475a3f00453/ARC-Easy)
fen bilimleri veri setinin 2.251 orijinal train ve 2.376 orijinal test
kaydının tamamı kullanıldı. Soru metni değiştirilmedi; seçenek etiketi ve
metni özgün sırası korunarak ikinci alana yazıldı. Cevap anahtarı
tarayıcıya verilmedi, yalnızca elle incelemede kullanıldı. Eşik 0,65 ve
12 ortak anlatım sözcüğü koşulu değiştirilmedi.

Tam soru Jaccard referansı 5.348.376 çift üzerinde hesaplandı.
0,65 ve üstündeki 71 çiftin tamamı LSH akışına ulaştı. Büyük bucket
atlanmadı ve gözlemlenebilir satırlar eksiksiz indekslendi. Bu 71 çiftin
15'i inceleme bulgusu oldu, 54'ü ortak bağlam koşulunda elendi ve ikisi
soru ile sıralı seçenekler birebir aynı olduğu için near taramasından
çıkarıldı. Son iki çifti ayrı `contamination.split_input_overlap`
taraması doğruladı.

| İnceleme kümesi | Aynı soru veya yakın yeniden yazım | Anlamlı varyant | Farklı soru |
| --- | ---: | ---: | ---: |
| Raporlanan çiftlerin tamamı (15) | 10 | 1 | 4 |
| Bağlam filtresinde elenenlerin tamamı (54) | 17 | 16 | 21 |
| 0,55–0,65 aralığındaki 86 çiftten seed 42 örneklemi (30) | 6 | 6 | 18 |

Raporlanan dört ilgisiz çift aynı pasajı kullanıyor fakat farklı bir
şeyi soruyor. Örneğin train 1.056 / test 271 aynı insan vücudu
girişini paylaşırken biri üreme organlarını, diğeri boşaltım
sisteminin işlevini soruyor. İncelemeye değer varyant dahil isabet 11/15
(%73,3); yalnız aynı sorular sayılırsa 10/15.

Kısa sorular bağlam filtresinin zayıf noktası. Train 193 / test 462
aynı güneş ışığı sorusunu farklı seçeneklerle soruyor. Soru Jaccard
skoru 1,00 olmasına rağmen 12 sözcük koşulunu geçmiyor. Eşik altındaki
örneklerden train 2.014 / test 1.843, havaya atılan topun hangi kuvvetle
yere döndüğünü iki farklı yazımla soruyor (skor yaklaşık 0,625).
Eşik altı sayılar rastgele örnekleme aittir; tüm veri setindeki
semantik tekrar sayısı olarak genellenemez.

Karar: bu gözlem yeni bir eşik veya davranış değişikliği açmaz; özellik
opt-in kalır. Sonraki doğrulamada kısa, özgül soru tekrarları ile ortak
pasaj altında farklı hedef soruları birbirinden ayırmak gerekir.

[Deney aracı](../../tests/arc_easy_declared_input_audit.py), yukarıdaki
revision'dan alınan Parquet dosyalarını doğrular ve yerelde sadece
satır numarası, kanıt skorları ve inceleme etiketlerini yazar.
`$source`, kaynak dosyaların `train.parquet` ve `test.parquet` olarak
bulunduğu dizindir. Koşu, mevcut Parquet opsiyonel bağımlılığını gerektirir.

```powershell
python -B tests/arc_easy_declared_input_audit.py $source --output $auditReport
```

### ARC-Easy Follow-Up: Short Questions and Shared Passages

Aynı ARC-Easy split'leri ve elle incelenmiş çiftler kullanıldı.
`declared_question_v2` aday üretimini değiştirmedi: 0,65 üstündeki
71 adayın tamamı yine LSH'den geçti ve iki birebir girdi ayrı exact
kuralında kaldı. Yalnızca [karar kanıtı](../03-rule-design/contamination-rules.md#declared-question-opt-in)
değişti.

| Aynı etiketli eşik üstü çiftler | Önce | Sonra |
| --- | ---: | ---: |
| Bildirilen yakın tekrar | 10 | 12 |
| Bildirilen anlamlı varyant | 1 | 3 |
| İlgisiz inceleme uyarısı | 4 | 0 |
| Kaçan yakın tekrar | 17 | 15 |
| Kaçan ilgili çift (tekrar ve varyant toplamı) | 33 | 29 |

Önceki 11 ilgili bulgunun tamamı korundu. Güneş ışığı ve fiziksel
değişim sorularında farklı seçenek dizileri olsa da ortak seçenek ve
korunan kısa soru ifadesi inceleme için yeterli kanıt verdi. Önceki
dört yanlış uyarıda ise ortak pasajın dışındaki asıl sorular ve
seçenekler ayrışıyordu. Bu dört çift raporlanmadı.

0,65'in altındaki çiftler bu değişikliğin kapsamı dışında; önceki
30 çiftlik tanı örneklemi değişmedi. Bu sonuç aynı ARC-Easy çiftleri
üzerinde iyileştirmedir, başka fen veri setlerinde sıfır yanlış uyarı
garantisi değildir. AQuA-RAT yeniden koşusunda 27 eşleşme ve GSM8K
yeniden koşusunda bilinen dört eşleşme korundu. Değişiklik sadece mevcut
`similarity.declared_input_candidates` opt-in'inde çalışır.

### Independent Short Question and Passage Check: SciQ

[SciQ](https://huggingface.co/datasets/allenai/sciq/tree/2c94ad3e1aafab77146f384e23536f97a4849815/data)
üzerinde 11.679 orijinal train ve 1.000 orijinal test kaydı kullanıldı.
Ne kayıt eklendi ne de split değiştirildi. Dört seçenek metne göre
sıralandı; doğru cevap anahtarı tarayıcıya verilmedi. İki görünüm ayrı
ölçüldü: soru ve seçeneklerden oluşan çoktan seçmeli görünüm, bir de
kaynaktaki `support` metninin sorunun önüne eklendiği pasaj deneyi.
[SciQ makalesindeki](https://ai2-website.s3.amazonaws.com/publications/welbl-crowdsourcing.pdf#page=7)
çoktan seçmeli görev pasajı modele vermez; ikinci görünüm o görevin
değerlendirme sözleşmesi değildir.

Her iki görünümde 0,65 ve aday üretimi sabit tutuldu. Gerçek CLI,
`2c755f6` commit'indeki `declared_question_v1` karar yordamıyla ve mevcut
`declared_question_v2` yordamıyla çalıştırıldı. Aday çiftleri iki sürümde
de birebir aynıydı. Tüm-çift Jaccard referansı kapsam içindeki satırlarda
ayrıca hesaplandı.

| Görünüm | Eşik üstü referans / LSH adayı | İnceleme çifti v1 → v2 | Bulgulu test satırı v1 → v2 |
| --- | ---: | ---: | ---: |
| Pasajsız | 84 / 83 | 13 → 21 | 12 → 20 |
| Pasajlı | 82 / 78 | 76 → 75 | 73 → 72 |

**Kısa tekrarlar:** Pasajsız görünümde eklenen sekiz çiftin tamamı aynı
soru veya yakın yeniden yazımdı. Önceki 13 çiftin 11'i yakın tekrar,
ikisi farklı sorulardı; bu iki uyarı kaldı. Bağlam filtresinde kalan
62 çiftten seed 42 ile seçilen 25 çiftin 20'si yakın tekrar, biri
anlamlı varyant, dördü farklı soruydu. Örneğin aynı hücresel solunum
sorusunda seçenek metni yazım farkı taşıyorsa birebir seçenek
doğrulaması bulunamayabiliyor. Eşik üstü tek LSH kaçağı da bir
yakın tekrardı; doğrudan filtreye verildiğinde de bağlam koşulunu
geçemedi. Bu sonuçlardan eşik altı semantik recall çıkarılamaz.

**Ortak pasaj:** Kaynak split'ler arasında iki birebir aynı, boş olmayan
pasaj çifti vardı. Biri aynı metinle elektronları ve ışığı ayrı hedefler
olarak soruyordu (train 9.844 / test 493); v2 bu ilgisiz çifti eledi.
Diğerinde destek metninin kendisi soru işareti içeriyordu (train 33 /
test 797). Son sorunun güvenli ayrımı belirsiz olduğu için çift kaldı.
V2'nin tuttuğu 75 çiftten seed 42 ile seçilen 25 çiftin sekizi yakın
tekrar, biri varyant, 16'sı farklı soruydu. Bu son grup, birebir aynı
pasaj koşuluna dayanan filtrenin benzer fakat farklı pasajları ayıramadığını
gösterir. Pasaj eklenince dokuz train satırı gözlem sınırlarını aştı;
pasajlı referans bunları kapsamaz. Pasajlı görünümde dört eşik üstü
LSH kaçağının üçü yakın tekrar, biri farklı soruydu.

Karar: 0,65 ve opt-in kapsamı değişmedi. Sekiz kısa tekrar kazancı
bağımsız corpus üzerinde gözlendi; ortak pasaj filtresi için yalnızca
iki birebir pasaj örneği bulunduğundan sonuç varsayılan açılış için
yeterli kanıt sayılmaz.

[Yeniden üretim aracı](../../tests/sciq_declared_input_audit.py)
sabit kaynak özetlerini ve elle okunan satır numaralarını doğrular.
`$source`, yukarıdaki revision'daki dosyaların yerelde `train.parquet`
ve `test.parquet` olarak bulunduğu dizindir. Parquet opsiyonel bağımlılığı
ve baseline commit'ini içeren Git geçmişi gerekir.

```powershell
python -B tests/sciq_declared_input_audit.py $source --output $auditReport
```

### Similar Passages with Different Final Questions

Aynı sabit SciQ ve ARC-Easy split'lerinde gerçek CLI ile
`declared_question_v2` ve `declared_question_v3` karşılaştırıldı.
0,65 aday eşiği, LSH yapılandırması ve aday çiftlerinin tamamı değişmedi.
[Yeni kontrol](../03-rule-design/contamination-rules.md#declared-question-opt-in)
yalnızca mevcut opt-in içinde çalışır. Birebir olmayan pasajlarda güçlü
sıralı metin ortaklığının yanı sıra ayrışan son sorular ve birbirini
desteklemeyen seçenekler gerekir. Ortak soru veya seçenek terimleri
incelemeyi koruyabilir.

| Aynı veri | Aday çift | İnceleme (v2 → v3) | Elle doğrulanan yanlış uyarı kaldırıldı |
| --- | ---: | ---: | ---: |
| SciQ, pasajlı | 78 | 75 → 46 | 29 |
| SciQ, pasajsız | 83 | 21 → 21 | 0 |
| ARC-Easy | 71 | 15 → 15 | 0 |

SciQ'dan çıkarılan 29 çiftin tamamı elle okundu ve farklı hedef
sorulardı. Örneğin benzer memeli pasajında biri kürkün hangi şeyi
koruduğunu, diğeri derinin altında hangi yapının yalıtım sağladığını
soruyordu (train 5.818 / test 904). Önceki sabit 25 çiftlik pasajlı
örneklemde 16 yanlış uyarının 12'si çıktı; sekiz tekrar ve bir varyant
korundu. Kalan dört yanlış uyarı ayırma veya metin kanıtı koşullarını
sağlamadı. Bu oran 46 kalan çiftin tamamı için bir isabet ölçüsü
değildir. ARC-Easy'de v2 sonrası bilinen yanlış uyarı zaten sıfırdı;
12 yakın tekrar ve üç varyantın tamamı korundu. Pasajsız SciQ'nun kısa
soru kazancı da değişmedi.

Kapsam: SciQ'nun pasajlı görünümü önceki gibi kısmi; bu değişiklik
indekslenmeyen kayıtları veya eşiğin altındaki çiftleri geri getirmez.
Yeni davranış varsayılan taramaya veya diğer kurallara yayılmadı.

[Yeniden üretim aracı](../../tests/near_passage_followup_audit.py)
iki sabit kaynak dizini ve v2 commit'ini içeren yerel Git geçmişiyle çalışır.

```powershell
python -B tests/near_passage_followup_audit.py $sciq $arc --output $auditReport
```

### SciQ Follow-up: Explicit Paragraphs and Short Repeats

Sabit SciQ ve ARC-Easy kaynaklarında `declared_question_v3` ile
`declared_question_v4` gerçek CLI üzerinden karşılaştırıldı. Kaynak
Parquet dosyaları depoya eklenmedi. Tarama yalnızca soru metnini ve
doğru seçenek işaretlenmeden seçenek listesini gördü; doğru cevap
etiketi yalnızca değişen çiftlerin elle incelemesinde kullanıldı.
Üç görünümde aday kimlikleri ve skorları aynı, eşik 0,65. Yeni
davranış yalnızca mevcut opt-in'de çalışır.

| Görünüm | Aday çift | İnceleme çifti v3 -> v4 | Kaldırılan farklı soru | Geri gelen kısa tekrar |
| --- | ---: | ---: | ---: | ---: |
| SciQ, pasajlı | 78 | 46 -> 44 | 3 | 1 |
| SciQ, pasajsız | 83 | 21 -> 22 | 0 | 1 |
| ARC-Easy | 71 | 15 -> 15 | 0 | 0 |

Pasajlı SciQ'daki önceki dört uyarının ikisi elendi: train 1.449 /
test 306 farklı hormon soruları, train 2.875 / test 240 farklı kemik
soruları. Sabit örneklemin dışında train 4.817 / test 925 de elle
doğrulanmış farklı bir soruydu. Uzaklık-yörünge çifti (9.807 / 696)
salt sayısal seçeneklerle, izotop çifti (5.625 / 91) ise ortak
çeldiricilerle kaldı. Aynı olguyu iki yönden soran 33 / 797 çifti
de incelemede tutuldu. Çıkan üç çiftin tamamı elle doğrulandı;
tutulan tekrarlarda veya varyantlarda kayıp yoktu.

Geri gelen 7.342 / 687, iki görünümde de aynı özgün çifttir: soru
birebir aynı, fakat aynı kavramı ölçen seçenek bir tarafta tek
kelime, diğerinde iki kelimeydi. Pasajsız sabit örneklemdeki 20
kaçmış tekrardan yalnız bu çift geri geldi. Yazım farkları ve
yeniden yazımlar genel olarak çözülmedi. ARC-Easy'nin 12 tekrarı ve
üç varyantı korundu. Pasajlı SciQ kapsamı hâlâ kısmi. Bu sonuçlar
genel recall veya varsayılan açılış iddiası değildir.

```powershell
python -B tests/near_passage_followup_audit.py $sciq $arc --round v4 --output $auditReport
```
