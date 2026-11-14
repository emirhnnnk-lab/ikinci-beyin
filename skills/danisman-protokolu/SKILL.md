---
name: danisman-protokolu
description: Danışmanlı (Fable advisor) Haiku ya da herhangi bir modelle iş yaparken ucuz denetim ve kesinleştirme protokolü. Danışman çağrısını sınırlar, her olgusal iddiayı etiketletir, son kontrolü makineye yaptırır. Advisor açık her oturumda ve alt ajan brifinde kullan.
---

# Danışman protokolü (ucuz denetim + kesinleştirme)

Amaç: danışmanın faydasını (doğrulama alışkanlığı) korurken maliyetini (her çağrıda tüm konuşmayı okuması) düşürmek.

## Kurallar

1. **Kabul ölçütleri (işe başlamadan).** Plan danışmana gitmeden önce işin başına 3-5 maddelik yazılı ölçüt koy; her madde kontrol edilebilir olsun (dosya var, komut çıktısı şu, sayı şu). Ölçütsüz işe başlanmaz. Chrome/Instagram işi varsa `chrome-duzeni` skill'ini de uygula (kilit al, tek sekme, bitince bırak).
2. **Çağrı noktaları: yalnız 2 yer, tavan 3 çağrı.** (a) plan: ölçütler yazıldıktan sonra, işe başlamadan; (b) bitiş: "Bitiş döngüsü"nden sonra. Bitişte ölçüt karşılanmadıysa düzelt ve tekrar çağır; en fazla 3. çağrıya kadar. 3. çağrıdan sonra hâlâ eksik varsa dur, şefe `eksik: …` raporla; sonsuz döngü yok. Plan çağrısı atlanırsa bunu sonda açıkça yaz. Kaç çağrı yaptığını sonda yaz.
3. **Önce dosya, sonra danışman.** Teslim öncesi çağrıdan önce çıktıyı dosyaya yaz ve 3-5 satırlık **iddia listesi** çıkar: `iddia — kanıt (test/web/dosya/hesap)`.
4. **Kesinleştirme etiketi.** Teslim metnindeki her olgusal iddia `[doğrulandı: araç]` ya da `[doğrulanmadı]` taşır. Etiketsiz sayı/tarih/isim teslim edilmez.
5. **Makine denetimi önce (ucuz kontrol).** Dosya var mı, test geçti mi, yazım/linter, sayı hesabı, tarih/olgu: advisor'dan önce makineye yaptır. Advisor yalnız makinenin yakalayamadığı şeye (mantık, eksik kapsam, yanlış yorum) bakar.
6. **Kendi işaretleme.** İş bitince çalışan model her ölçütü kanıtla (dosya yolu ya da komut çıktısı) kendisi `[x]`/`[ ]` işaretler. Kanıtsız `[x]` geçerli değil.
7. **Kısa oturum.** Bir iş, bir oturum. Uzun sohbette danışman pahalılaşır.
8. **Token notu.** Advisor çağrısına uzun çıktı yapıştırma; 3-5 satır özet + dosya yolu ver.
9. **Overloaded:** 60-90 sn bekle, 1 kez tekrar dene; olmazsa danışmansız devam et ve bunu açıkça yaz. Danışman sözü uydurma.
10. **Denetim döngüsü:** danışman düzeltme isterse uygula ve yeniden çağır (tavan 3. çağrı); son turda yalnız karşılanmayan ölçütleri ve olgusal hataları düzelt. Hâlâ eksikse kural 2'deki gibi dur ve şefe `eksik: …` yaz.
11. **Karar defteri:** her danışman çağrısından sonra kasadaki `Danışman Kararları.md` dosyasına tek satır ekle: `tarih | oturum | iş | danışman ne dedi (onay/düzelt + neden, ≤20 kelime) | uygulandı mı`. Advisor'ın sözü oturum kapanınca kaybolmasın diye.
12. **Ders kuralı:** iş başında `Danışman Kararları.md` dosyasının son 15 satırını oku. Aynı tür hata 2 kez geçmişse kasadaki `Çalışma sistemi.md` ya da ilgili skill'e kalıcı kural olarak **öner**; kendi başına skill değiştirme. Öneriyi `ACIK-ISLER.md`'ye `bekliyor-sahip` satırı olarak yaz.

## Bitiş döngüsü

1. Ölçüt tablosunu doldur: `[x] ölçüt — kanıt: <yol/çıktı>`.
2. Makine kontrolleri çalışsın (kural 5); kırık olanı düzelt.
3. Bitiş advisor çağrısı (b). Eksik varsa düzelt → çağır. 3 çağrıda bitmezse dur, `eksik: …` raporla.

## Teslim sonu şablonu

```
Danışman çağrısı: N (tavan 3; atlanan çağrı varsa belirt)
Kabul ölçütleri:
- [x] ... — kanıt: <yol/çıktı>
- [ ] ... — eksik: ...
İddia listesi:
- ... [doğrulandı: Bash/test]
- ... [doğrulanmadı]
Makine denetimi: <ne çalıştı, sonuç>
```

## Sessiz çalış (token, 15.11)
kullanıcı işçi ekranını okumuyor; şef özetliyor. Bu yüzden:
- Ara anlatım yok ("şimdi şunu yapıyorum…" yazma). Araç çağır, sus.
- Uzun çıktıyı ekrana basma; dosyaya yaz, yolunu ver.
- Bitiş raporu en fazla 5 satır: ne yapıldı, dosya yolu, ölçütler ✓/✗, eksik, kullanıcı'dan istenen tek şey.
