# Masaüstü Arayüzünde Rapor Karşılaştırma

Durum: uygulandı. Karşılaştırma testleri ve SQuAD doğrulaması tamamlandı.

## Hedef ve Sınır

`evalproof gui` içinde iki yerel EvalProof JSON raporu seçip,
verisetlerine yeniden erişmeden farkları incelemek ve tam sonucu
dışa aktarmak. İki profil veya iki scan raporu kabul edilir.
Karşılaştırma, [CLI sözleşmesini](../05-cli-and-reports/cli-contract-and-exit-codes.md#compare-command)
ve [mevcut JSON sözleşmesini](../05-cli-and-reports/json-report.md#comparison-report) kullanır.
Arayüzden yeni profil üretme, fark üzerinden CI politikası, grafik,
rapor geçmişi, yeni detector ve dedup davranışı kapsam dışıdır.

## Kullanıcı Akışı

1. Mevcut `Inputs` ve `Results` yanına `Compare` sekmesi eklenir.
   Tarama başlangıç ekranı olarak kalır. `Compare` açıkken taramaya
   özel klasör, dosya ve `Run scan` kontrolleri gizlenir.
2. İki ayrı satırdan `Baseline` ve `Candidate` için birer JSON dosyası
   seçilir. Sol/eski ve sağ/yeni yönü sonuçta aynı kalır. Uzun yollar
   salt okunur kaydırılabilir alanlarda görünür; aynı ada sahip farklı
   dosyalar ayırt edilebilir. Dosya seçici iptal edilirse seçim değişmez.
3. İki seçim yapıldığında `Compare reports` etkinleşir. Seçim tarama
   ya da karşılaştırmayı otomatik başlatmaz. `Swap` yönleri değiştirir;
   yeni karşılaştırma kullanıcı tarafından başlatılır. Aynı rapor iki
   tarafta seçilebilir ve normal karşılaştırma kuralları geçerlidir.
4. Rapor seçimi değiştiğinde, yer değiştirdiğinde veya yeni işlem
   başlatıldığında önceki karşılaştırma ve dışa aktarma sıfırlanır.
   Tarama ekranındaki sonuçlar bundan etkilenmez. Başarılı sonuçtan
   sonra `Export JSON` tam karşılaştırmayı kaydeder.

## Sonuç Görünümü

- Sonuç başlığı rapor türünü ve her iki raporun EvalProof sürümünü
  gösterir. İlk karşılaştırma öncesi, işlem sırasında, boş sonuç,
  değişiklik yok, hata ve iptal ayrı durumlar olarak ele alınır.
  Hiçbir durum `pass` veya `clean dataset` diye sunulmaz.
- **Profil:** Tek tablo: dosya/ölçüm, baseline, candidate, fark, durum.
  İlk filtre `Changes & limits`: değişen değer veya payda, farklı
  fingerprint, tek tarafta görülen kayıt ya da karşılaştırma sınırı.
  `All` eşit satırları da gösterir. Seçili satırın altında iki
  payda, kapsam, alan ve varsa karşılaştırılamama nedeni görünür.
  Oran farkı yüzde puanı olarak gösterilir. Null, eşitlik ve sıfır
  üç ayrı durumdur; hash farkı sayısal delta olarak çizilmez.
- **Scan:** Aynı tablo düzeninde yönlü exact-sızıntı satırları önce,
  kural gözlemleri sonra gelir. Her yön etkilenen/karşılaştırılabilen
  satır sayılarını ve oranı gösterir. Satır ayrıntısında mevcut
  yeni/artık gözlenmeyen/korunan grup sayıları ve rapordaki sınırlı
  temsilci fingerprint'leri bulunur. Uyuşmayan yön boş delta ve
  açıklama gösterir. Diğer kurallarda yalnız gözlenen bulgu adedi
  vardır: devre dışı kural, aktif ama sıfır bulgulu kuraldan ayrılır.
- Tablo yatay/dikey kaydırılır ve sayfada en çok 100 satır gösterir.
  Sayfa sırası JSON sırasına dayanır; scan yönlerini önce göstermek
  sabit bir sunum gruplamasıdır. Profil filtresi ve sayfalama dışa
  aktarılan JSON'u değiştirmez. Renkler kalite hükmü vermez.

## Uygulama Tasarımı

1. **Tek hesaplama yolu.** Mevcut Tk arka plan sürecine
   `compare <baseline> <candidate> --json --output <geçici dosya>`
   geçir. Argümanlar liste olarak aktarılır; shell çalıştırılmaz.
   Dosya türü, sürüm, boyut, kapsam ve eşleştirme kontrolü CLI'ya ait.
   JSON parse ve filtre indekslerini hazırlama Tk olay döngüsü dışında;
   Tk yalnız geçerli sonucu teslim alır ve bir sayfa çizer.
2. **Tek aktif iş.** Tarama ve karşılaştırma aynı anda başlamaz.
   İş sahibini tarama/karşılaştırma olarak açıkça tut. Mevcut
   worker, poll, Cancel ve pencereyi kapatma akışını paylaş;
   karşılaştırma için yüzdelik ilerleme uydurma, belirsiz ilerleme
   göstergesi kullan. İptal geldiğinde geç dönen sonuç uygulanmaz,
   geçici dosya temizlenir ve dosya seçimleri korunur. Pencere
   kapanırken çalışan süreç durdurulur; Tk'ya sonradan erişilmez.
3. **Bağımsız ekran durumu.** Karşılaştırma girdisi ve çıktısı tarama
   girdisinden, kural seçiminden ve raporundan ayrı tutulur. Sunum
   yardımcıları mevcut karşılaştırma satırlarını etiketler ve biçimler;
   delta veya grup hesabını tekrar etmez. Sınırlı kapsam başarıyla
   tamamlanmış bir işlem olabilir. Karışık rapor tipleri, hasarlı,
   büyük veya okunamayan dosyalar CLI hatasından kullanıcıya gösterilir.
4. **Tam ve korumalı export.** Başarılı işin geçici JSON çıktısı,
   sonuç geçerliliğini yitirene veya pencere kapanana kadar saklanır.
   Dışa aktarma onu atomik olarak kopyalar; önizleme gibi kısaltılmaz
   veya yeniden hesaplanmaz. CLI'daki çıktı/girdi çakışma kontrolü
   küçük bir ortak yardımcıya çıkarılır. Çözülmüş yol ve dosya
   kimliğiyle her iki girdi ve alias'ları korunur; yazma hatası
   geçerli karşılaştırmayı silmez. Rapor içindeki artifact yolları
   açılmaz; ham dataset veya bulgu kanıtı arayüze yüklenmez.

## Teslim Sırası

1. `Compare` sekmesi, dosya seçimi ve ayrı durum modeli.
2. Worker üzerinden iki raporun karşılaştırılması, hata/iptal yönetimi
   ve profile/scan sonuç görünümleri.
3. Tam JSON dışa aktarımı, regresyon testleri ve temiz wheel doğrulaması.
   Onaydan sonra kullanımı README ve mevcut CLI/masaüstü belgesine ekle.

## Kabul Ölçütleri

- Bir profil çifti için yön, paydalar, yüzde puanı, sıfır ve eksik
  kapsam GUI ile CLI'da aynı. Baseline ile candidate yer değiştirince delta işareti
  değişir. Profil filtresinde payda değişimi kaybolmaz.
- Bir scan çifti için gerçek exact split grupları ve eksik split
  gerekçesi görünür. Diğer kural adetleri düzeldi/yeni gibi gösterilmez.
  Aynı adlı farklı raporlar, Unicode ve köşeli parantezli yollar açılır.
- İptal, kapanış, dosya değiştirme, karışık tip, bozuk veya büyük
  rapor ve eski sonucun yeniden gösterilmemesi için regresyon testi.
  Çıktı girdi raporuna veya hardlink/symlink alias'ına yazılamaz.
  Sayfalanan ve filtrelenen görünümden alınan export, CLI çıktısıyla
  aynı tam JSON'dur.
- Gerçek test raporlarıyla GUI smoke ve 760 x 570 minimum pencere
  boyutunda Windows Tk kontrolü. Büyük sentetik raporda Tk
  yanıt vermeye ve Cancel çalışmaya devam eder. Mevcut scan, sonuç
  ve export testleri korunur. Temiz wheel repo dışından denenir.
- SQuAD 1.1/2.0 profil ve scan raporlarıyla yerel uçtan uca kontrol;
  raporlar ve ham kaynaklar depoya eklenmez. Uygulama ayrı onayla
  başlar; push bu planın parçası değildir.

## Doğrulama Kaydı

A/B [doğrulamasındaki SQuAD 1.1 ve 2.0 raporları](2026-12-12-compare-dataset-versions-plan.md#b-doğrulama-kaydı)
Windows Tk arayüzünde, 760 x 570 boyutunda seçildi. Profil tablosunda
train için +42.720 ve dev için +1.303 satır farkı doğrulandı.
Scan tablosunda train -> validation için 6 -> 7 etkilenen satır,
4 yeni, 3 artık gözlenmeyen ve 3 korunan grup; test bölümü olmayan
iki yönde kapsam sınırı doğrulandı. Her iki tam JSON dışa aktarımı,
aynı raporlar için CLI çıktısıyla byte düzeyinde eşleşti.
