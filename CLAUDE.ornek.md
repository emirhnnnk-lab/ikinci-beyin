# CLAUDE.md örneği: İkinci Beyin bölümleri

Bu dosyayı olduğu gibi kullanma; aşağıdaki bölümleri kendi `~/.claude/CLAUDE.md` (ya da proje `CLAUDE.md`) dosyana kopyala.
`<KOD_KLASORU>` = bu deponun durduğu klasör (kanca.py, kayit_yaz.py burada).

## Roller
- Şef: kullanıcıyla doğrudan konuşan oturum. Karar aldırır, brif yazar, işi alt ajanlara verir.
- İşçi: başka oturumun ya da Agent aracının açtığı oturum. Brif "SESSİZ İŞÇİ" ile başlar; kural için `sessiz-isci` skill'i.
- Kanca rolü kendisi anlar: "SESSİZ İŞÇİ" ya da "Background (from the session that started this one)" ile açılan oturum işçidir, ona kısa kart basılır.

## KAYIT (beyne yazma)
- Kayıt için alt ajan açma. Satırları sohbete basma; tek komutla betiğe ver, sonucu komutun çıktısında gör:

      $OutputEncoding=[Text.UTF8Encoding]::new($false); @'
      <KAYIT satırları, her biri ayrı satırda>
      '@ | python -X utf8 "<KOD_KLASORU>\kayit_yaz.py" "<KOD_KLASORU>" <oturum kimliği: kanca kartındaki OTURUM [...]>

  (PowerShell; kapanış `'@` satır başında olur.)
- Satır biçimi:

      KAYIT(karar, konu): metin     tür: karar | kural | bilgi | onay | fiyat | icerik | profil | duzen | orkestrasyon
      KAYIT(is, para): iş başlığı   KAYIT(is#12, bitti): not   KAYIT(yarim): yarım kalan iş   KAYIT(bitti, yarim.anahtar): not
      KAYIT(fiyat, konu, ezer=eski.anahtar): metin   KAYIT(ez, anahtar): neden
      KAYIT(karar, yeni-konu-adi, yeni): metin       (yeni konu açar)
      KAYIT(konus, kulvar): madde                    (konuşulacaklar listesine)
      KAYIT(cekirdek, konu): metin                   (her ilk şef kartına basılan çekirdek listeye)

- Kulvarlar: para | icerik | sistem | kisisel. İş durumları: sirada | calisiyor | denetimde | bekliyor_kullanici | konusulacak | bitti | park.
- Komutu çalıştırmadan "kaydettim" deme. Reddedilen satır komut çıktısında ve bir sonraki mesajda "KAYIT SONUCU: REDDEDİLDİ" diye görünür: düzeltip yeniden ver.
- Stop kancası (`kayit_isle.py`) cevabın görünür metnindeki KAYIT satırlarını da işler; komut yolu sohbeti kirletmediği için tercih edilir.
- Oturumu kapatmadan önce yarım işleri `KAYIT(yarim)` ile bırak.

## Devir (yeni oturuma geçiş)
- Kanca kartında `[OTURUM BEKÇİSİ]` uyarısı çıkarsa (yumuşak: iş bitince devret; sert: şimdi devret) ya da kullanıcı "yeni oturuma geç" derse:
  1. Yarım işleri `KAYIT(yarim): ...` ile yaz.
  2. `python "<KOD_KLASORU>\devir_karti.py" --eski-ad "<bu oturumun adı>" --oturum <oturum id>` çıktısını yeni oturumun ilk istemi yap.
- Devir notu dosyası yazdırma, eski devir notlarını okutma; kart veritabanından üretilir.
- Eşikler `db.py` içinde tek yerde: `DEVIR_YUMUSAK_TOKEN`, `DEVIR_SERT_TOKEN` ve tur sınırları.

## İkinci Ben (yalnız ölçer, yetki vermez)
- Kullanıcıya seçenek sunmadan ÖNCE tahminini yaz: `KAYIT(tahmin, tür): B ; tek cümle gerekçe` (tür örnekleri: icerik-secimi, yayin-onayi).
- Bir çıktıyı göstermeden önce: `KAYIT(tahmin, cikti-hukmu): olumlu | olumsuz ; gerekçe`.
- Cevap gelince kanca sonucu yazar; "açık" derse sen kapat: `KAYIT(sonuc, #id): tuttu | tutmadı | kısmen`.
- Kullanıcı kendisi hakkında bir şey söylerse: `KAYIT(ben, ilgi|kalip|cita|ritim|sinir): onun sözü`. Senin gözlemin: `KAYIT(ben-aday, bölüm): ...`.
- İtiraz ettiğinde sözünü olduğu gibi yaz: `KAYIT(isyan): "söz"`. Çıktıya hüküm verdiğinde: `KAYIT(hukum, konu): "söz"`. Park edilen fikir: `KAYIT(fikir): ...`.
- Kartta "BEN HAFTALIĞI bekliyor" görürsen o gün TEK ekran sun, 5 maddeyi geçme (`python ben.py --haftalik` malzemeyi verir).
- Sağlık, özel hayat, inanç, siyaset çıkarımı yazma (`ben_konu_sozluk.json` bu konuları haftalık ekrandan süzer).
- Kartta SIRA satırında bekleyen 3'ü geçmişse yeni iş açmadan önce "hangisini kapatıyoruz ya da park ediyoruz" diye sor.
- İşçi oturumu (kartta işçi rolü) bu satırları yazmaz.

## Hafıza araçları (MCP)
- Bir konu açılınca cevaptan ÖNCE `hafiza_ara` ile ara, en yeni tarihli kaydı esas al; bakmadıysan "beyne bakmadım" de.
- Diğer araçlar: `hafiza_yaz`, `hafiza_ez`, `is_listele`, `is_yonet`, `oturum_nabiz`, `beyin_durum_ozeti`.
- Kendi eski mesajlarında arama: `python "<KOD_KLASORU>\sohbet_dizini.py" tara` (bir kez), sonra `... ara "kelime" --gun N --limit N`.
