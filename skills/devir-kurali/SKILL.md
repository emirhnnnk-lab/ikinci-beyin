---
name: devir-kurali
description: Kanca "[OTURUM BEKÇİSİ]" devir uyarısı verdiğinde, bağlam çok uzadığında ya da kullanıcı "yeni oturuma geç" dediğinde devir kartıyla yeni oturuma geçme kuralı. Şef için yeni şef oturumu; işçi için "bir iş bitti, yeni oturum" düzeni.
---
# Devir kuralı
Sinyal: kanca kartında [OTURUM BEKÇİSİ] uyarısı (YUMUŞAK: zorunlu değil, iş teslim edilince ya da yeni konu açılmadan devret; SERT: şimdi devret) ya da kullanıcı "yeni oturuma geç" der. Kanca oturum AÇAMAZ; açmak modelin ya da kullanıcının işi.
1. Yarım işleri yaz: KAYIT(yarim): ... (her biri tek satır, en çok 5).
2. Çalıştır: python "<KOD_KLASORU>\devir_karti.py" --eski-ad "<bu oturumun adı>" --oturum <oturum id>
3. Şefsen: çıktıyı OLDUĞU GİBİ yeni oturumun ilk istemi yap. Ekleme yapacaksan en çok 3 satır. Eski oturumu kullanıcının onayı olmadan arşivleme.
4. Yeni şefin ilk işi: oturuma ad ver. Kart "ROL: ŞEF" imzası taşır; kanca bunu görünce şef kartını basar.
5. İşçiysen yeni oturum açma; şefe "iş bitti/yarım: <çıktı yolu>" de, dur. Tek iş bitti → o oturum kapanır (bir iş, bir oturum); yeni iş yeni oturum.
Devir notu dosyası YAZILMAZ ve yeni şefe eski notlar okutulmaz; kart yeter. Kart eksik kalırsa yeni şef hafiza_ara ile tamamlar.
Çalışan işçi varken devir: işçi bildirimleri yeni oturuma ulaşmayabilir; işçinin çıktı dosyası taşır. Her bekleyen işçi için KAYIT(yarim): ad | görev | çıktı dosyası | durum satırı yaz (kart yeni şefe taşır); yeni şefe "bildirim gelmezse çıktı dosyasına bak" de. Yumuşak uyarıda devir ertelenebilir (işçi varsa bitmelerini bekle, yeni işçi açma).
