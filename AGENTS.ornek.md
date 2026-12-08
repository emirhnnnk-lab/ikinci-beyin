# AGENTS.md örneği: başka ajan araçları için ortak beyin bölümü

Claude dışındaki bir ajan aracı (örneğin Antigravity) aynı beyne bağlanacaksa bu bölümü çalışma klasöründeki `AGENTS.md` dosyasına koy. Kurallar `CLAUDE.ornek.md` ile aynıdır, yalnız komut yolları açık yazılmıştır.

## Ortak beyin: kayıt, devir, hafıza, İkinci Ben
Kanca her mesajda beyin kartını ya da farkını ekler. Kartta `OTURUM [kimlik]` satırı = senin oturum kimliğin; aşağıdaki komutlarda onu kullan.
- Sessiz işçi: brif "SESSİZ İŞÇİ" diyorsa ara anlatım yazma, araç çağır sus; uzun çıktıyı dosyaya yaz, yolunu ver; rapor dosyası (MD) yazma; dönüş en çok 3 satır. Brifte olmayan bilgiyi uydurma, eksikse "eksik: ..." de. Göndermek, yayınlamak, silmek, şifre/kart/kod girmek senin işin değil.
- KAYIT (beyne yazma): satırları sohbete basma; tek komutla betiğe ver, sonucu komut çıktısında oku (PowerShell; kapanış `'@` satır başında):
  `@'` + satırlar + `'@ | python -X utf8 "<KOD_KLASORU>\kayit_yaz.py" "<KOD_KLASORU>" <OTURUM kimliği>`
  Biçim: `KAYIT(karar, konu): metin` (tür: karar | kural | bilgi | onay | fiyat | icerik | profil | duzen | orkestrasyon); `KAYIT(is, para): iş başlığı`; `KAYIT(is#12, bitti): not`; `KAYIT(yarim): yarım kalan iş`; `KAYIT(bitti, yarim.anahtar): not`; `KAYIT(ez, anahtar): neden`. Komut "REDDEDİLDİ" derse düzeltip yeniden ver. Komutu çalıştırmadan "kaydettim" deme.
- Devir: bekçi uyarırsa ya da kullanıcı "yeni sohbete geç" derse: önce yarım işleri `KAYIT(yarim)` ile bırak, sonra `python "<KOD_KLASORU>\devir_karti.py" --eski-ad "<bu konuşmanın adı>" --oturum <OTURUM kimliği>` çıktısını kullanıcıya ver (yeni konuşmaya o yapıştırır). Devir notu yazma, eski devir notlarını okuma.
- OTURUM BEKÇİSİ: `[OTURUM BEKÇİSİ - ...]` satırı gelirse devir hazırla (eşikler `db.py` içinde `DEVIR_YUMUSAK_TOKEN` / `DEVIR_SERT_TOKEN` ve tur sınırları). Satırda "token ölçülemedi, tur yedeği" yazıyorsa token okunamadı, yalnız tur sayısına bakılıyor demektir.
- Hafıza araçları (MCP merkez beyin): bir konu açılınca cevaptan ÖNCE `hafiza_ara` ile ara, en yeni tarihli kaydı esas al, bilinen şeyi kullanıcıya sorma; bakmadıysan "beyne bakmadım" de. Diğer araçlar: `hafiza_yaz`, `is_listele`, `is_yonet`, `oturum_nabiz`.
- İkinci Ben (yalnız ölçer, yetki vermez): brifle gelen işçiysen bunları yazma; kullanıcıyla doğrudan konuşuyorsan yaz, hepsi `kayit_yaz.py` yoluyla:
  - Seçenek sunmadan ÖNCE tahminin: `KAYIT(tahmin, tür): B ; tek cümle gerekçe`. Bir çıktıyı göstermeden önce: `KAYIT(tahmin, cikti-hukmu): olumlu | olumsuz ; gerekçe`. "Açık" kalırsa kapat: `KAYIT(sonuc, #id): tuttu | tutmadı | kısmen`.
  - Kullanıcı kendisi hakkında bir şey söylerse: `KAYIT(ben, ilgi|kalip|cita|ritim|sinir): onun sözü`; gözlemin için `KAYIT(ben-aday, bölüm): ...`. Üstlendiği iş ve bir daha sorulmaması gereken için `KAYIT(cekirdek, konu): metin`.
  - İtiraz ederse sözünü olduğu gibi: `KAYIT(isyan): "söz"`. Çıktıya hüküm verirse: `KAYIT(hukum, konu): "söz"`. Park edilen fikir: `KAYIT(fikir): ...`.
  - Sağlık, özel hayat, inanç, siyaset çıkarımı yazma.
