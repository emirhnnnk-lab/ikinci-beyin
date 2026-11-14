# İkinci Beyin (Claude Code yardımcıları)

Claude Code ile çok oturumlu çalışırken oturumlar arası bilgi kaybını azaltan küçük bir araç seti: oturum başı kontrolü, açık işler takibi, danışmanlı (advisor) çalışma kuralı ve Chrome sekme düzeni.

## Ne işe yarar?
- **beyin/**: Python betikleri. Oturum başında "not düşülmemiş bir şey var mı", açık iş triyajı, kasa sağlık taraması, DEVAM dosyasını arşivleme gibi işleri yapar. Model çağırmaz, ağa çıkmaz, silme yapmaz.
- **skills/**: Claude Code skill'leri.
  - `danisman-protokolu`: Haiku gibi ucuz bir modeli, daha güçlü bir danışmanla (advisor) birlikte çalıştırma kuralı.
  - `is-takip`: Açık işleri tek bir `ACIK-ISLER.md` dosyasında tutma.
  - `chrome-duzeni`: Birden çok oturum aynı Chrome'u kullanırken sekme ve hesap karışıklığını önleme.

## Kurulum
1. `beyin/` klasörünü `~/.claude/beyin/` içine kopyala.
2. `skills/` içindeki her klasörü `~/.claude/skills/` içine kopyala (örn. `~/.claude/skills/is-takip/SKILL.md`).
3. Kendi dosya yollarını ortam değişkenleriyle tanıt (Windows'ta "Ortam Değişkenleri" ya da PowerShell'de `setx`):
   - `BEYIN_KASA`: Obsidian kasanın (not klasörünün) yolu. Verilmezse `~/Obsidian Vault`.
   - `BEYIN_KARIYER`: Çalışma klasörün (DEVAM.md, ACIK-ISLER.md burada). Verilmezse `~/kariyer`.
   - `BEYIN_HAFIZA`: Claude Code hafıza klasörün (MEMORY.md'nin olduğu yer). Verilmezse `~/.claude/memory`.
4. Skill dosyalarındaki `<KARIYER>/` yer tutucusunu kendi çalışma klasörünün yoluyla değiştir (ya da `BEYIN_KARIYER` ile aynı yolu kullan).
5. Kontrol: `python ~/.claude/beyin/triyaj.py` çalışıyorsa kurulum tamam.

## Notlar
- Bu araç bir kişisel düzen için yazıldı; kendi ihtiyacına göre sadeleştirebilirsin. Önce küçük bir klasörle dene.
- `beyin/durum/` (oturum kayıtları) ve kişisel notlar paylaşılmaz; yeniden oluşur.
- Skill'ler Türkçe yazılmış iş kuralları içerir. Kendi süreçlerine göre düzenle.
- Hesap adları ve kişisel bilgiler yer tutucu (`@hesap-1` gibi) olarak bırakıldı.
