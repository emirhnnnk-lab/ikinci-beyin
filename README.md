# İkinci Beyin v2 (Claude Code için ortak hafıza ve kanca seti)

Claude Code ile çok oturumlu çalışırken oturumlar arası bilgi kaybını azaltan bir araç seti. v1'deki küçük betiklerin yerine tek bir SQLite veritabanı (`beyin.db`) ve onu besleyen kancalar var.

Bu araç bir kişinin kendi çalışma düzeni için yazıldı; rol adları (şef / işçi), kulvarlar (para / icerik / sistem / kisisel), saat blokları ve eşikler o düzenden geliyor. Kendi ihtiyacına göre sadeleştir. Önce boş bir klasörle dene.

## Ne işe yarar?
- **`kanca.py` (UserPromptSubmit kancası):** Oturumun ilk mesajında şef ise durum kartı basar (açık işler, kullanıcıyı bekleyen işler, uyarılar, mesajla eşleşen hafıza kayıtları). Sonraki mesajlarda yalnız farkı basar: yeni eşleşen kayıtlar, başka oturumların yazdıkları, devir uyarısı (`[OTURUM BEKÇİSİ]`). "SESSİZ İŞÇİ" ile açılan oturuma kısa kart basar. Hata olursa sessizce `{}` döner, sohbeti kilitlemez. Antigravity (Gravity) kanca yükünü de tanır (testlerle doğrulandı; Antigravity tarafının kurulumu bu belgede yok).
- **`kayit_isle.py` (Stop kancası) ve `kayit_yaz.py`:** `KAYIT(tür, konu): metin` satırlarını beyne yazar: karar, kural, fiyat, iş açma/kapatma, yarım kalan iş, konuşulacaklar, İkinci Ben satırları. Biçim için `CLAUDE.ornek.md`.
- **`devir_karti.py`:** Yeni oturuma geçerken veritabanından devir kartı üretir (yarım kalanlar, son 24 saatte yazılanlar, açık işler). Devir notu dosyası gerekmez.
- **`mcp_beyin.py` (MCP sunucusu):** `hafiza_ara`, `hafiza_yaz`, `hafiza_ez`, `hafiza_geri_al`, `is_listele`, `is_yonet`, `oturum_nabiz`, `beyin_durum_ozeti`, `limit_yaz`, `icerik_borusu`, `gozlem_veya_oneri_ekle`, `oneri_izin_isle`, `islenmemis_gec` araçları.
- **`kasa_kopru.py`:** Beyindeki kayıtların okunur Markdown aynasını bir not klasörüne (ör. Obsidian kasası) yazar.
- **`ben.py` (İkinci Ben):** Tahmin/sonuç kaydı ve haftalık "senden öğrendiklerim" ekranı malzemesi (`python ben.py --haftalik`). Sağlık, inanç gibi konular `ben_konu_sozluk.json` ile süzülür.
- **Diğerleri:** `yedek.py` / `geri_yukle.py` (günlük yedek, 14 gün), `gunluk.py` (günde bir öz-denetim, kanca tetikler), `saglik.py`, `senkron.py` (çalışma klasöründeki KARARLAR.md ve hafıza klasörünü beyne senkronlar), `sohbet_dizini.py` (kendi eski mesajlarında arama), `cekme.py`, `sira.py`, `ruya.py`, `neden.py`, `yakim.py`, `yakala.py`.
- **`skills/`:** `devir-kurali`, `is-takip`, `sessiz-isci`, `cave-man`.
- **`agents/`:** `isci`, `denetci`, `ozetci`, `katip` alt ajan tanımları.

Model çağırmaz, ağa çıkmaz. Python standart kütüphanesi yeter; `psutil` kuruluysa birkaç sağlık kontrolü onu kullanır, yoksa o kontroller atlanır. Testler için `pytest` gerekir.

## Kurulum
1. Bu klasörü bir yere koy (aşağıda `<KOD_KLASORU>`). Python 3.11 ile denendi.
2. Ortam değişkenlerini tanıt (Windows'ta "Ortam Değişkenleri" ya da PowerShell'de `setx`). Hepsi isteğe bağlı:
   - `BEYIN_KOK`: veritabanı, log, yedek ve kasa aynası burada durur. Verilmezse `~/.ikinci-beyin`.
   - `BEYIN_CALISMA`: çalışma klasörün (KARARLAR.md, CLAUDE.md, AGENTS.md burada aranır). Verilmezse `BEYIN_KOK`.
   - `BEYIN_HAFIZA`: Claude Code hafıza klasörün (MEMORY.md'nin olduğu yer). Verilmezse `~/.claude/projects/<BEYIN_CALISMA yolunun harf/rakam dışı karakterleri '-' yapılmış hali>/memory`.
   - `BEYIN_KASA`: not klasörün (ör. Obsidian kasası). Verilmezse `BEYIN_KOK/kasa`.
   - `BEYIN_MUSTERI_KONULARI`: kasada "Müşteriler.md" notuna gidecek konu adları, virgülle (`konu-1,konu-2`).
   - `BEYIN_SEF_OTURUM_ADI`: şef oturumuna kendi verdiğin ad varsa; kanca bu adı görünce oturumu şef sayar.
   - Eski `MERKEZ_*` değişkenleri (`MERKEZ_BEYIN_DB`, `MERKEZ_KANCA_LOG`, `MERKEZ_YEDEK_DIS` ...) verilirse bunların önüne geçer. `MERKEZ_BEYIN_DB` verilince kanca kendini "test/kopya" modunda sayar: senkron, kasa aynası ve günlük kontrol çalışmaz.
3. Veritabanını kur (bir kez): `python <KOD_KLASORU>/kur.py`. Kanca ve MCP sunucusu veritabanı yoksa kendiliğinden kurmaz, uyarı verir.
4. Kancaları bağla: `settings.ornek.json` içindeki `hooks` bölümünü kendi `~/.claude/settings.json` (ya da proje `.claude/settings.json`) dosyana ekle, `<KOD_KLASORU>` yer tutucusunu değiştir.
5. MCP sunucusunu bağla: `mcp.ornek.json` içeriğini proje `.mcp.json` dosyana ekle, yer tutucuyu değiştir.
6. `CLAUDE.ornek.md` bölümlerini kendi `CLAUDE.md` dosyana kopyala. Başka bir ajan aracı da bağlanacaksa `AGENTS.ornek.md`.
7. `skills/` içindeki her klasörü `~/.claude/skills/` içine, `agents/` içindeki dosyaları `~/.claude/agents/` içine kopyala. Skill dosyalarındaki `<KOD_KLASORU>` yer tutucusunu değiştir.

## İlk çalıştırma (kontrol)
PowerShell'de, boş bir deneme klasörüyle:

```powershell
$env:BEYIN_KOK = "$env:TEMP\beyin-deneme"
python <KOD_KLASORU>\kur.py
"KAYIT(karar, deneme, yeni): ilk karar" | python <KOD_KLASORU>\kayit_yaz.py <KOD_KLASORU> deneme-oturum
python <KOD_KLASORU>\devir_karti.py --eski-ad "Deneme" --oturum deneme-oturum
```

`kayit_yaz.py` her satır için `yazildi | ...` ya da red nedeni basar; `devir_karti.py` "DEVİR KARTI | ..." ile başlayan kartı basar. İlk kanca çağrısında kartta "SAĞLIK: günlük kontrol tetiklendi ama sonuç dosyası yok" uyarısı görünebilir: günlük kontrol ayrı süreçte koşar, sonucu sonraki çağrıda okunur.

Kancayı elle denemek için stdin'e Claude Code'un gönderdiği biçimde JSON ver: `{"session_id": "deneme-1", "prompt": "merhaba", "hook_event_name": "UserPromptSubmit"}`. Çıktı `{"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": "MERKEZ BEYİN | ..."}}` biçimindedir. Dikkat: Windows PowerShell 5.1 boruya BOM ekleyebilir; kanca o zaman `{}` döner ve `kanca.log`'a `JSONDecodeError: Unexpected UTF-8 BOM` yazar. Elle denemeyi Python `subprocess` ile ya da Git Bash'ten yap.

Testler (boş geçici `BEYIN_KOK` ile, kod klasöründe):

```powershell
$env:BEYIN_KOK = "$env:TEMP\beyin-test"
python -m pytest -q
```

Bu paylaşım sürümünde sonuç: 278 geçti, 0 atlandı.

## Bilinen sınırlar
- Windows 11 + Python 3.11 üzerinde denendi. Linux/macOS denenmedi. Testler `psutil` kurulu ortamda koşuldu; `psutil`'siz koşu denenmedi.
- Saat dilimi sabit İstanbul (UTC+3). Çalışma blokları (`db._calisma_blogu_belirle`), devir eşikleri (`DEVIR_YUMUSAK_TOKEN`, `DEVIR_SERT_TOKEN`) ve "kullanıcıyı bekleyen en çok 3" tavanı koda gömülü; değiştirmek için kodu düzenle.
- Türkçe metinlerle ayarlandı (arama, kök bulma, konu çıkarma). Başka dilde arama kalitesi denenmedi.
- Rol adları ve model adları (fable_sef, opus_isci, sonnet_isci ...) bir kişinin düzeninden geliyor.
- `ben.py` tohumlama ve `yakim.py` Claude Code döküm klasörünü (`~/.claude/projects/...`) okur; `sohbet_dizini.py tara` tüm `~/.claude/projects/**/*.jsonl` dosyalarını okur. Yalnız okur, ama kendi mesajların beyin veritabanına girer.
- `yakala.py` Windows'a özgü (pano, kısayol tuşu). Testlerde yalnız kayıt kısmı denendi; pencere ve kısayol denenmedi.
- Kasa aynası (`kasa_kopru.py`) not klasörüne yazar; içerik değişmediyse dosyaya dokunmaz. Gerçek kasanı bağlamadan önce boş bir klasörle dene. `BEYIN_KOK` içinde `kasa_baglanti_kapali` adlı dosya varsa gerçek kasaya yazmaz.
- Kanca, oturum başına token tahminini Claude Code döküm dosyasından okur; döküm biçimi değişirse tur sayısına düşer.
- Paylaşım sürümünden çıkarılanlar: kişisel veriye bağlı ya da tek seferlik göç betikleri, onlara bağlı testler, kişisel eylem kuralları kancası.
