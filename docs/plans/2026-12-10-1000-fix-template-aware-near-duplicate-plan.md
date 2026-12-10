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
