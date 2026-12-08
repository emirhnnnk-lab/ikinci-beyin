---
name: is-takip
description: Oturum başında ve bir iş bitince/kalınca açık işleri tek yerde (merkez beyin iş kuyruğu: is_listele / is_yonet) tutar. Her oturum başında kuyruğa bakar, iş bitince/kalınca KAYIT(is#N, ...) satırı yazar, şef "bekliyor_kullanici" listesini kısaca gösterir. Oturum geçişinde iş ve karar kaybını önler.
metadata:
  type: process
---

# İş takibi (beyin kuyruğu)

Tek kaynak: merkez beyindeki iş kuyruğu. Okuma `is_listele`, yönetim `is_yonet`; yazma `KAYIT(is, para): iş başlığı` / `KAYIT(is#12, bitti): not` / `KAYIT(yarim): yarım kalan iş` satırıyla (kayit_yaz.py ya da Stop kancası işler; kayıt için alt ajan açılmaz).

## Her oturum başında
1. Kuyruğa bak (`is_listele`; şef kartındaki SIRA satırı da özetler).
2. Kendi oturumunun işleri varsa durumlarını kontrol et.
3. Şef ise: `bekliyor_kullanici` işlerini 3-5 kısa madde olarak göster.

## Her iş için kayıt
- Durum (kayit_isle.py'nin kabul ettiği): `sirada`, `calisiyor`, `denetimde`, `bekliyor_kullanici` (onay/karar lazım), `konusulacak`, `bitti`, `park`.
- Kulvar: `para`, `icerik`, `sistem`, `kisisel`.
- Id'yi kuyruk verir (`is#N`); elle id üretme.
- Bitti işler silinmez, durumu `bitti` olur.

## Kurallar
1. Yalnız kendi işini değiştir. Yazmadan önce `is_listele` ile tekrar bak (başka oturum değiştirmiş olabilir).
2. İş bitince veya yarım kalınca güncelle (`KAYIT(is#N, bitti)` / yarım kalan için `KAYIT(yarim): ...`). Yarım kalmak da bir durumdur; sessiz bırakma.
3. Kullanıcı bir karar verirse `KAYIT(karar, konu): metin` yaz; aynı konuda eski karar varsa `ezer=eski.anahtar` ile indir.
4. `bekliyor_kullanici` en fazla 3 olsun (kart tavanı aşınca uyarır). Dördüncüyü açmadan önce birini kapat ya da kullanıcıya sor.
5. Yeni iş açarken aynı işin zaten kaydı var mı bak (`is_listele`); varsa yeni kayıt açma.
6. Gizli bilgi (kullanıcı adı, numara, şifre) kuyruğa yazılmaz.

## Şef gösterimi (örnek)
```
Bekliyor-kullanıcı (3):
- #12 <iş başlığı 1>
- #15 <iş başlığı 2>
- #18 <iş başlığı 3>
```

## Konuşulacaklar
Konuşulacaklar = iş kuyruğunda durum=`konusulacak` satırları. Şef `KAYIT(konus, kulvar): madde` yazar; vakit verildiyse maddenin başına `[vade: GG.AA]` yazar (kart bunu okur). Kart tek satır `KONUŞULACAK: N madde` + vadesi bugün/geçmiş olanları basar; tam liste `is_listele durum=konusulacak`.
Dürüst sınır: sohbet kapalıyken hatırlatma TETİKLENMEZ. Vade, o saatten sonraki ilk oturum açılışında gösterilir.

## Tahmin kaydı
Kullanıcıya bir çıktı göstermeden hüküm tahminini `KAYIT(tahmin, cikti-hukmu): olumlu | olumsuz ; gerekçe` satırıyla yaz; hüküm gelince kanca sonucu işler, "açık" derse `KAYIT(sonuc, #id): tuttu | tutmadı | kısmen`.
