---
name: chrome-duzeni
description: Birden çok oturum aynı Chrome'u kullandığında (özellikle Instagram) sekme çöplüğünü ve hesap karışıklığını önler. Chrome'a dokunmadan önce kilit alır, tek Instagram hesabı kuralı, her oturum tek sekme, iş bitince temizlik. Chrome/tarayıcı tool'u (claude-in-chrome, Browser pane) kullanan her oturumda uygula.
---

# Chrome düzeni

Sorun: birkaç oturum aynı anda Chrome'da Instagram açıyor, sekmeler birikiyor, hangi hesapta olunduğu belli olmuyor (şahsi @hesap-1 ile şirket @hesap-2 karışabiliyor).

Kilit dosyası: `<KARIYER>/CHROME-KILIT.md` (tek satır/blok, tek kaynak).

## Kilit formatı

```
oturum: <oturum adı>
hesap: none | @hesap-1 | @hesap-2
saat: <alındığı an, YYYY-MM-DD HH:MM>
sekme: <bu oturumun açtığı sekme sayısı>
```

Boşta: `oturum: none` yazılı. Kilit yoksa dosyayı oluştur.

## Kurallar

1. **Kilit al.** Chrome'a dokunmadan (sekme açma, gezinme, tıklama) önce `CHROME-KILIT.md`'yi oku.
   - `none` ise: kendi oturum adını, hesabı ve saati yaz. Sonra tekrar oku; kendi adın yazılıysa kilit senin.
   - Dolu ve kendi değilse: bekle. Kilitlenen oturum uzun bekliyorsa şefe sor, kendi başına kilidi ele geçirme.
2. **Bayat kilit = 30 dk'dan eski `saat`.** Bayat kilidi devralabilirsin: kendi adını yaz, raporunda önceki sahibin adını an. Önceki sahibin sekmelerini kapatma; yalnız şefe bildir. Kilidi tutan oturum çalıştığı sürece `saat`'i en az 15 dk'da bir tazeler (yoksa meşru uzun iş bayat sayılıp devralınır).
3. **Aynı anda tek Instagram hesabı.** Kilit `hesap:` alanında tek değer taşır. İkinci bir oturum farklı hesap istiyorsa bekler.
4. **Tek sekme.** Her oturum yalnız bir sekme açar. Varsa kendi sekmesini yeniden kullanır; yeni sekme açmadan önce tab listesine bak (`tabs_context`).
5. **Hesap değiştirmeden önce doğrula.** Sayfada hangi hesapta olunduğunu profil adından/handle'dan kontrol et. Eşleşmiyorsa dur; çıkış yapma, şifre girme (bunlar yasak) — şefe sor.
6. **Bitince temizle.** İş bitince veya yarım kalınca: kendi sekmelerini kapat, kilidi `oturum: none` yap, `sekme: 0` yaz.
7. **Kilit ve işi birlikte güncelle.** Kilit alınmadan yapılan Chrome işi sayılmaz; bitince kilit bırakılmadan oturum kapanmaz.

## Yasak

- Başka oturumun sekmesini kapatmak ya da onun hesabında gezinmek.
- Kilit bırakmadan oturumu kapatmak.
- Şifre, kod, kişisel veri Chrome'da yazmak (Instagram girişi kullanıcı'da).

## Hızlı kontrol

- Oturum başında: `CHROME-KILIT.md` → dolu mu, kimin, ne zaman.
- Bitişte: kendi sekmeleri kapandı mı, kilit `none` mu.
