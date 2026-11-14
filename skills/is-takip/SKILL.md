---
name: is-takip
description: Çok oturumlu çalışmada açık işleri tek dosyada (ACIK-ISLER.md, kariyer kökü) tutar. Her oturum başında okur, iş bitince/kalınca kendi satırını günceller, şef her turda "bekliyor-sahip" listesini kısaca gösterir. Oturum geçişinde iş ve karar kaybını önler.
metadata:
  type: process
---

# İş takibi (ACIK-ISLER.md)

Tek kaynak: `<KARIYER>/ACIK-ISLER.md`.

## Her oturum başında
1. Dosyayı oku.
2. Kendi oturumunun satırları varsa durumlarını kontrol et.
3. Şef ise: `bekliyor-sahip` satırlarını 3-5 kısa madde olarak göster.

## Her iş için satır
Sütunlar: `id | iş | sahibi (oturum adı) | durum | sonraki adım | tarih`.
- Durum: `açık`, `bekliyor-sahip` (onay/karar lazım), `bitti`.
- Yeni id: son id + 1 (I-01, I-02 …).
- Bitti satırları silinmez, durumu `bitti` olur; ayda bir kasaya arşivlenir.

## Kurallar
1. Yalnız kendi satırını değiştir. Yazmadan önce dosyayı tekrar oku (başka oturum değiştirmiş olabilir).
2. İş bitince veya yarım kalınca güncelle. "Yarım kaldı" da bir durumdur; sessiz bırakma.
3. kullanıcı bir karar verirse "Kararlar" bölümüne bir satır ekle; kararı ilgili işe yansıt.
4. `bekliyor-sahip` en fazla 3 olsun. Dördüncüyü açmadan önce birini kapat ya da şefe sor.
5. Yeni iş açarken aynı işin zaten satırı var mı bak; varsa yeni satır açma.
6. Gizli bilgi (kullanıcı adı, numara, şifre) bu dosyaya yazılmaz.

## Mevcut kayıtlarla ilişki
- `DEVAM.md`: günlük kayıt (ne oldu). Açık iş burada değil, `ACIK-ISLER.md`'de.
- Tarihli notlar varsa: açık işler `ACIK-ISLER.md`'ye taşınır.
- Kasa `Yarım İşler.md` / `Günlük Rota.md` ve `~/.claude/beyin/triyaj.py`: henüz bu dosyayı okumuyor. Birleştirme betik değişikliği ister; kullanıcı onayı olmadan yapılmaz (I-16).

## Şef gösterimi (örnek)
```
Bekliyor-kullanıcı (3):
- I-01 Docker push onayı
- I-03 X paylaşımı onayı
- I-05 hesap adı + karar
```
