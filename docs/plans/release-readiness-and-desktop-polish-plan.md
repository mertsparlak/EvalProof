# Release Hazırlığı ve Masaüstü Görsel Cila

Durum: yerel hazırlık ve görsel cila uygulandı. İlk inceleme referansı:
`feat/dataset-trust-next` / `e693262`. Yayın kararı, uzak CI,
tag ve push ayrı adımlar olarak açık.

## Karar

Dal yerelde release adayı, henüz yayına hazır değil. Önceki doğrulamada
570 test, ayrıca doğru PyArrow sürümüyle 32 Parquet testi geçti. Temiz
Windows wheel ile scan, profile, compare ve Tk çalıştı. SQuAD'ın iki
sürümünden gelen profil ve tarama karşılaştırmalarında GUI export'u CLI ile
byte düzeyinde aynıydı. Bu kanıt dalın mevcut işlemlerini destekler;
yeni bir release adayının hedef commit'ine ait CI sonucunun yerini tutmaz.

Dal yerel `main` üzerinde 24 commit, yereldeki `origin/main` referansı
üzerinde 25 commit ileride; bunlar fetch edilmeden görülen değerler.
GitHub [Releases sayfasında](https://github.com/mertsparlak/EvalProof/releases)
yayın yok. Repo'da sürüm `1.1.0`; GH kaynak release'i için bunu korumak
ve ileride PyPI dağıtımını ayrı bir karar olarak almak önerilir.
Tercih edilen ilk dağıtım: açıkça bu GitHub reposundan kaynak kurulum,
temiz ve izole ortam. PyPI yayını, mevcut ürün ve CLI adını değiştirmeyi
gerektiren bir karar olarak ele alınmıyor.

## Öncelik Sırası

| Sıra | İş | Bitme ölçütü |
| --- | --- | --- |
| P0 | Kurulum kimliğini netleştir | [PyPI'daki `evalproof`](https://pypi.org/project/evalproof/) başka bir projeye ait. README ve release notu bu GitHub reposunu ve izole kaynak kurulumunu gösterir; `pip install evalproof` bu repo için önerilmez. PyPI yayını ancak ayrı dağıtım adı ve olası import/CLI çakışmaları ayrıca çözüldükten sonra düşünülür. |
| P0 | Çıktının giriş olarak yeniden keşfedilmesini önle | GUI'nin varsayılan `evalproof_comparison.json` çıktısı boş bir proje klasörüne konulduğunda scan envanteri 0'dan 1'e çıktı ve dosya `evaluation_dataset` oldu. Mevcut scan/profile çıktı istisnalarına uygun olarak yalnız bu varsayılan adı hariç tut. Scan ve profile varsayılan keşif regresyon testleri ekle; genel JSON desenlerini değiştirme. Özel isimli çıktıların dataset kökü dışında tutulmasını belgeye yaz. |
| P1 | Masaüstü release kapısını çalıştır | Mevcut CI Ubuntu üzerinde; Tk testleri Tcl/Tk veya ekran yoksa atlanabiliyor. Önceki ek wheel pytest tekrarında da aralıklı bir Tcl başlatma skip'i gözlendi. Release kontrolünde Windows'ta gerçek Tk ile kurulu wheel'den scan ve iki compare türü, export, iptal ve yeniden açılış çalışır; GUI gate'inde skip başarı sayılmaz. Linux GUI desteği duyurulacaksa Tcl/Tk ve sanal ekranla ayrıca doğrula; doğrulanmayan platformu vaat etme. |
| P1 | Aynı adaydan paket ve CI kanıtı üret | Bir SHA seç; temiz kaynak snapshot'ından wheel ve sdist oluştur, lisans ve giriş noktalarını kontrol et, repo dışında base ve Parquet extra kur. Tam test, mevcut 100 bin satırlık smoke, temiz/bulgulu/hatalı CLI exit kodları ve GUI/CLI JSON eşliği çalışır. Sürüm metadata/runtime/raporda aynı kalır. Mevcut CI adayı hedef SHA ile eşleşmeli: henüz push izni olmadığı için yerel aday hazırlanabilir, uzaktaki son kapı açık kalır. |
| P1 | İlk kullanıcı deneyimi ve release notları | GitHub kaynak kurulum yolu, Tk gereksinimi, örnek mini dataset, scan/profile/compare kullanımı, kısmi kapsam ve opt-in davranışı kısa bir notta yer alır. Yayımlanacak dosyalarda kullanıcı dataset'i, audit çıktısı veya özel yol yok. Final tag/yayın ancak ayrıca onaylanır. |
| P2 | Sınırlı masaüstü cilası | Mevcut Tk/ttk üzerinde ilk üç ekranın görsel hiyerarşisini ve okunabilirliğini iyileştir. Bağımsız yerel commit. Release'i bloke etmez. Release'e dahil edilirse aynı P1 kapıları son commit'te yeniden koşar. |

## Görsel Cila Tasarımı

1. **Önce bağımlılıksız tasarım.** Mevcut sekmeleri, native dosya
   seçicilerini ve `Treeview` tablolarını koru. Açık nötr taban, tek
   vurgu rengi ve tutarlı boşluk/buton stilleri kullan. Birincil aksiyon
   olan tarama/karşılaştırma öne çıksın; Swap, Cancel ve Export ikincil
   kalsın. Başlıklar büyümeden sekmeler arasında hiyerarşi netleşsin.
2. **Tablo ve durum okunabilirliği.** Baseline/Candidate başlıkları,
   hizalı sayılar, belirgin klavye odağı, görünür satır seçimi ve
   kesilmeyen uzun dosya adları. Kapsamı eksik, uygulanamaz ve sıfır
   durumları metinle ayrılır. Artan veya azalan metriği kalite puanı
   gibi yeşil/kırmızıya boyama. Detay alanı seçili satırı takip etsin;
   kaydırma ve tam JSON export aynı kalır.
3. **İki referans, tek kısa deneme.**
   [Sun Valley ttk / sv-ttk](https://github.com/rdbende/Sun-Valley-ttk-theme)
   mevcut ttk kontrolleri için Windows 11/Fluent görünümü sunan hafif
   tema adayı. Normal Tk kontrollerine ttk kadar stil uygulamaz;
   mevcut liste ve detay kutularını ayrı kontrol etmek gerekir.
   [ttkbootstrap tema galerisi](https://www.ttkbootstrap.org/en/latest/themes.html)
   tablolar, sekmeler ve yoğun araç ekranları için alternatif örnekler
   sunar; ilk turda tasarım referansı olarak kullan. Tema kütüphanesini
   temel pakete ekleme. Bir deneme gerekirse geçici ortamda yap; lisans
   ve Tcl/Tk uyumu doğrulanmazsa mevcut bağımlılıksız stil kalır.
4. **Kabul:** aynı sentetik veride önce/sonra `Inputs`, `Results` ve
   `Compare` ekran görüntüleri. 760x570 ve normal pencere, Windows
   %100/%150 DPI, uzun Unicode yol, klavyeyle akış, görünür ilk tablo
   satırı ve kısmi kapsam etiketi. Tabloların, iptalin ve JSON export'un
   davranışı değişmez. Web/Electron, yeniden yazım, dark mode tercihi,
   dashboard ve grafik bu turda yok.

## Roadmap'te Release Sonrasına Kalanlar

- [Onaylı statik roadmap](../../ROADMAP.md#delivery-audit), dataset trust
  A-D çalışmaları ve [profil/scan karşılaştırması](2026-12-12-compare-dataset-versions-plan.md)
  tamamlandı. Release öncesi yeni kural yok.
- Gerçek kullanım geri bildiriminden sonra 64 MiB rapor sınırı,
  büyük çıktı hacmi ve yoğun LSH bucket kapsamını tekrar değerlendir.
  Şu an sınırlar belgeli; yeniden kalibrasyon release şartı değil.
- Provider adaptörleri yalnız roadmap'teki somut kanıt eşiği aşılırsa
  açılır. Model yardımlı değerlendirme mevcut statik aracın ayrı işi,
  release kapsamı değil.

Deneysel `template_aware` ve `declared_input_candidates` kapalı
kalmaya devam eder. Mevcut tarama varsayılanları veya JSON/CI sözleşmeleri
görsel cila sırasında değiştirilmez.

## Yerel Doğrulama

- GitHub kaynak kurulumu ve [release notu](../releases/1.1.0.md)
  eklendi. Varsayılan karşılaştırma çıktısının kökte ve alt klasörde
  scan/profile girdisine karışmadığı test edildi; diğer JSON dosyaları
  keşfedilmeye devam ediyor.
- `80cebf6` snapshot'ından sdist ve wheel oluşturuldu; lisans ve CLI
  giriş noktası doğrulandı. Repo dışında base ve Parquet kurulumları
  gerçek Tk ile scan ve iki compare türünü, tam JSON eşliğini, iptali ve
  yeniden açılışı tamamladı. Bu smoke'un Windows CI karşılığı eklendi;
  uzak iş bu dalda çalıştırılmadı.
- İlk üç sekme aynı sentetik örnekle 1040x720 boyutunda önce/sonra
  görüntülendi. İlk görünür satır 760x570 boyutunda ve 150% Tk ölçeğinde
  kontrol edildi. Bu bir tema bağımlılığı değil; yerleşik ttk stili,
  sütun hizası, odak durumu ve görsel hiyerarşi güncellemesidir.

## Çalışma Alanı Yeniden Tasarımı

- [Linear'ın tasarım incelemesi](https://linear.app/now/how-we-redesigned-the-linear-ui)
  gezinme, başlık ve işlem alanlarının ayrılmasına; [shadcn/ui Data Table](https://ui.shadcn.com/docs/components/base/data-table)
  sonuç tablosu ile filtre/çıktı kontrollerinin hiyerarşisine referans.
  [GitHub Desktop](https://docs.github.com/en/desktop/making-changes-in-a-branch/committing-and-reviewing-changes-to-your-project-in-github-desktop)
  baseline/candidate yönünün ve seçili farkın açık tutulmasına referans.
- [AI Elements](https://github.com/vercel/ai-elements) ve [Prompt Kit](https://github.com/ibelick/prompt-kit)
  incelendi. Sohbet odaklı parçalar aktarılmadı. Yerel Tk bileşenleri ve
  uygulamanın paleti korunuyor; üçüncü taraf kodu, logo, görsel veya
  bağımlılık alınmadı.
- Sonuç görünümünde değer farkları ve kapsam sınırları, yalnız paydası
  değişen ölçümlerden önce gelir. Seçilen satırın iki değeri, kapsamı
  ve nedeni geniş ekranda sağda, dar ekranda altta. Bu sunum önceliği
  veri, kural, CLI veya dışa aktarılan JSON sözleşmesi değildir.
