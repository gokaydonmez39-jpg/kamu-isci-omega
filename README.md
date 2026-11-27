# Kamu İşçi Bildirim Merkezi Ω

Ayrı, ücretsiz standart GitHub Actions çalıştırıcısı ile saatlik kamu ilanı aday keşfi. 113 başlangıç rotası (81 il sağlık, 17 bakanlık ve diğer kaynaklar). SQLite kalıcı durum, `current.json` okunabilir çıktı. Adaylar kesin ilan değildir; resmi belge, güncellik, başvuru koşulu ve tarih ayrıca doğrulanır. İlk sayfa PARTIAL, dinamik filtre ve sayfalama tam kabul değildir. Ham PDF/metin, aday kişisel verileri ve sırlar saklanmaz; genel ilan bağlantıları, durum, belge hash'i ve önceden gözden geçirilmiş başlangıç ilanları saklanır. Bu depo yalnız Kamu İşçi sistemi içindir. ChatGPT bildirim görevi ayrı çalışır; doğrudan push API yoktur. Ücretsiz standart public runner, GitHub zamanlama gecikmeleri ve politikaları geçerlidir.

İkinci keşif yolu: Kariyer Ağacı yalnızca İŞKUR PDF bağlantılarını bulmak için kullanılır; üçüncü taraf tarihleri kesin veri değildir. Süreç ilanı filtreleri, son tarama adayları ve belge inceleme rotasyonu geliştirilmiştir. Önceki kayıtlar SQLite içinde korunur.

Tarihli RG fihrist keşfi (bugün/dün; resmî bağlantılar, tam nüsha kabulü değil), açık arşiv sayfalama, bölgesel PDF keşfi ve kalıcı `job_events_review_required` kayıtları. Olay kaydı gönderim kanıtı değildir. Tarih-only ilanlarda 72/24 saat kesin alarmı üretilmez. Yeni kaynaklar başlangıç veya alternatif rota; erişim kanıtı bir sonraki çalışmada değerlendirilir.
