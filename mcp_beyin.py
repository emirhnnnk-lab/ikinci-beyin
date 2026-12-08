# Merkez Beyin: bagimliliksiz, satir-satir UTF-8 JSON-RPC 2.0 stdio MCP sunucusu.
# Claude Code (Fable/Opus/Sonnet) ve Antigravity (Carbon/Neon) icin ortak arac seti sunar.
import importlib
import io
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import db

MCP_BUSY_MS = 4000
MCP_DENEME = 2
db.ayarla(busy_ms=MCP_BUSY_MS, deneme=MCP_DENEME)

_DB_YOLU = os.path.join(os.path.dirname(os.path.abspath(__file__)), "db.py")


def _mtime(yol):
    try:
        return os.stat(yol).st_mtime_ns
    except OSError:
        return 0


_DB_MTIME = _mtime(_DB_YOLU)


def _db_tazele():
    """db.py dosyasi degistiyse (kod duzeltmesi) modulu yeniden yukler; acik oturumlara duzeltme ulasir."""
    global _DB_MTIME
    simdiki = _mtime(_DB_YOLU)
    if simdiki and simdiki != _DB_MTIME:
        try:
            importlib.reload(db)
            db.ayarla(busy_ms=MCP_BUSY_MS, deneme=MCP_DENEME)
            _DB_MTIME = simdiki
        except Exception:
            _DB_MTIME = simdiki

HAFIZA_KATEGORILERI = [
    "profil",
    "karar",
    "zevk_ret_onay",
    "calisma_duzeni",
    "hesap_varlik",
    "kural",
    "fiyat",
    "orkestrasyon",
    "icerik",
    "md_senkron",
]

KULVARLAR = ["para", "icerik", "sistem", "kisisel"]

TOOLS = [
    {
        "name": "beyin_durum_ozeti",
        "description": (
            "Sohbet basinda veya ortasinda cagirilir. Saate gore calisma blogunu, "
            "oturum devir durumunu, para kulvari onceliklerini, kanal borusunu, "
            "izin bekleyen onerileri ve konuyla ilgili guncel hafizayi tek ozet metin olarak dondurur."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "konu_ipucu": {
                    "type": "string",
                    "description": "Guncel konu veya arama ipucu; ilgili hafiza kayitlarini one cikarir.",
                },
                "ortam": {
                    "type": "string",
                    "enum": ["antigravity", "claude_code", "codex", "bilinmiyor"],
                    "description": "Cagiran calisma ortami (varsayilan: bilinmiyor).",
                },
                "oturum_id": {
                    "type": "string",
                    "description": "Aktif oturum kimligi; verilirse oturum nabzi ve devir uyarisi ozete eklenir.",
                },
            },
        },
    },
    {
        "name": "hafiza_yaz",
        "description": (
            "Once hafiza_ara ile konuyu ara. Ayni bilgi icin AYNI anahtara yaz. Konu zorunlu. "
            "Ayni konudaki her eski kayit icin eziyor (artik gecersiz) ya da kalsin (yan yana gecerli) de. "
            "Suresi olan karar icin gecerlilik_bitis ver ya da suresiz=true de. "
            "kaynak_oturum_id: brifteki OTURUM kimligi. "
            "Baska konudaki sozcukce guclu benzer kayitlar da hukum ister (benzer_kayit_hukmu): yanlis konuya yazmis olabilirsin. "
            "Kart numarasi/sifre/API anahtari yazilmaz (gizli_veri)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "anahtar": {
                    "type": "string",
                    "description": "Benzersiz ve kisa karar/bilgi anahtari (orn. 'sirket_kurulum_fiyati').",
                },
                "kategori": {
                    "type": "string",
                    "enum": HAFIZA_KATEGORILERI,
                    "description": "Kaydin ait oldugu hafiza kategorisi.",
                },
                "icerik": {
                    "type": "string",
                    "description": "Guncel karar, kural veya bilgi metni.",
                },
                "konu": {
                    "type": "string",
                    "description": "Zorunlu konu (kucuk harf-tire). Mevcut konulardan sec; yoksa yeni_konu=true.",
                },
                "eziyor": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Bu yeni kaydin gecersiz kildigi canli kayit anahtarlari (arsive iner).",
                },
                "kalsin": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Ayni konuda yan yana gecerli kalacak canli kayit anahtarlari.",
                },
                "gecerlilik_bitis": {
                    "type": "string",
                    "description": "Gecici karar icin bitis tarihi (YYYY-MM-DD); bitis gunu dahil gecerli.",
                },
                "suresiz": {
                    "type": "boolean",
                    "description": "Gecici gibi gorunen metni bilerek suresiz yazarken true.",
                },
                "yeni_konu": {
                    "type": "boolean",
                    "description": "Konu canlida yoksa ve gercekten yeni bir is ise true.",
                },
                "kaynak_model": {
                    "type": "string",
                    "description": "Bilgiyi ureten veya kaydeden model adi (varsayilan: sistem).",
                },
                "kanit": {
                    "type": "string",
                    "description": "Kaydin dayandigi dosya yolu, konusma veya kanit referansi (islenmemis:<id> yazilirsa o satir islendi olur).",
                },
                "neden": {
                    "type": "string",
                    "description": "Bu kaydin neden yazildigi veya eski kararin neden degistigi.",
                },
                "kaynak_oturum_id": {
                    "type": "string",
                    "description": "Brifteki OTURUM [kimlik] degeri (kendi yazmani ayirt etmek icin).",
                },
                "kaynak_ortam": {
                    "type": "string",
                    "enum": ["antigravity", "claude_code", "codex", "bilinmiyor"],
                    "description": "Kaydi yazan calisma ortami (opsiyonel).",
                },
                "beklenen_zaman": {
                    "type": "string",
                    "description": (
                        "Opsiyonel: guncelledigin kaydi okudugunda gordugun guncelleme_zamani; kayit sonradan "
                        "baska oturumca degistiyse RED (baska_oturum_degistirdi)."
                    ),
                },
            },
            "required": ["anahtar", "kategori", "icerik", "konu"],
        },
    },
    {
        "name": "hafiza_ez",
        "description": (
            "Yeni kayit yazmadan canli kayitlari arsive indirir (artik gecersiz kararlar). "
            "hafiza_geri_al ile geri alinabilir."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "anahtarlar": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Arsive indirilecek canli kayit anahtarlari.",
                },
                "neden": {"type": "string", "description": "Neden gecersiz sayildigi."},
                "yerine_gecen": {
                    "type": "string",
                    "description": "Varsa onlarin yerine gecen canli kaydin anahtari.",
                },
            },
            "required": ["anahtarlar", "neden"],
        },
    },
    {
        "name": "hafiza_geri_al",
        "description": "Arsiv satirini (hafiza_ara arsiv_dahil=true ile gorulen id) canliya geri koyar.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "arsiv_id": {"type": "integer", "description": "hafiza_arsiv satir kimligi."},
                "ezeni_ez": {
                    "type": "boolean",
                    "description": "Geri alinani ezen kayit hala canliysa onu da arsive indir (yoksa ikisi yan yana kalir ve uyari doner).",
                },
            },
            "required": ["arsiv_id"],
        },
    },
    {
        "name": "islenmemis_gec",
        "description": (
            "KARARLAR.md'den gelen islenmemis satirin karar OLMADIGINA hukmedip kuyruktan gecer. "
            "Karar ise hafiza_yaz kanit alanina islenmemis:<id> yazarak isle."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "id": {"type": "integer", "description": "islenmemis satir kimligi."},
                "neden": {"type": "string", "description": "Neden karar olmadigi."},
            },
            "required": ["id", "neden"],
        },
    },
    {
        "name": "limit_yaz",
        "description": (
            "get_usage sonrasi limit olcumunu kaydeder (limit.son_olcum, konu orkestrasyon-model): haftalik yuzde zorunlu, "
            "5 saatlik yuzde opsiyonel. Zaman her yazista guncellenir; eski hal arsive inmez. Kanca sef brifinde "
            "'LIMIT: haftalik %X (olcum SS:DD, N saat once) -> kademe' satirini bu kayittan basar (6 saatten eskiyse uyarir)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "yuzde_haftalik": {"type": "number", "description": "Haftalik tum modeller yuzdesi (0-100)."},
                "yuzde_5saat": {"type": "number", "description": "5 saatlik pencere yuzdesi (0-100, opsiyonel)."},
                "not": {"type": "string", "description": "Kisa not (opsiyonel; ornegin Fable kovasi, sifirlanma saati)."},
            },
            "required": ["yuzde_haftalik"],
        },
    },
    {
        "name": "hafiza_ara",
        "description": (
            "Canli hafizada anahtar kelime veya kategoriyle arama yapar. "
            "Eski ezilmis kararlari karistirmaz; yalnizca arsiv_dahil=true verilirse arsivi de gosterir."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "sorgu": {
                    "type": "string",
                    "description": "Anahtar, icerik veya kanit icinde aranacak kelime.",
                },
                "kategori": {
                    "type": "string",
                    "enum": HAFIZA_KATEGORILERI,
                    "description": "Yalnizca belirli bir kategoride ara (opsiyonel).",
                },
                "arsiv_dahil": {
                    "type": "boolean",
                    "description": "True verilirse ezilmis arsiv kayitlarini da sonuca ekler.",
                },
                "limit": {
                    "type": "integer",
                    "description": "En fazla dondurulecek kayit sayisi (varsayilan: 15).",
                },
            },
        },
    },
    {
        "name": "gozlem_veya_oneri_ekle",
        "description": (
            "Modellerin kullanıcı hakkinda topladigi gozlemleri (gozlem) veya proaktif fikir ve "
            "firsat onerilerini (oneri) kullanıcıdan izin istemek uzere kaydeder. "
            "Kesin kural olarak yazmaz, izin_bekliyor kutusuna atar; daha once reddedilen ayni baslik engellenir."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "tur": {
                    "type": "string",
                    "enum": ["gozlem", "oneri"],
                    "description": "Kayit turu: gozlem (profil/davranis ogrenimi) veya oneri (fikir/firsat).",
                },
                "kategori": {
                    "type": "string",
                    "enum": [
                        "profil_ogrenimi",
                        "para_firsati",
                        "icerik_fikri",
                        "sistem_iyilestirme",
                        "uyari",
                    ],
                    "description": "Gozlem veya onerinin sinifi.",
                },
                "baslik": {
                    "type": "string",
                    "description": "Kisa, ayirt edici baslik.",
                },
                "detay": {
                    "type": "string",
                    "description": "Gozlem veya onerinin acik ve uygulanabilir detayi.",
                },
                "ureten_model": {
                    "type": "string",
                    "description": "Gozlem/oneriyi ureten model adi (orn. opus, sonnet, carbon).",
                },
                "dayanak_veri": {
                    "type": "string",
                    "description": "Bu gozlem veya oneriyi destekleyen somut veri veya gozlem notu.",
                },
            },
            "required": ["tur", "kategori", "baslik", "detay", "ureten_model"],
        },
    },
    {
        "name": "oneri_izin_isle",
        "description": (
            "kullanıcı bir gozlem veya oneriye onay/ret verdiginde isler ya da bekleyenleri listeler. "
            "karar='onayla' ise gozlemi kalici hafizaya, icerik fikrini icerik borusuna, diger oneriyi "
            "is kuyruguna terfi ettirir. karar='reddet' ise tekrar onerilmemek uzere reddedilenlere kaydeder. "
            "karar='listele' ise izin bekleyen kayitlari dondurur."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "karar": {
                    "type": "string",
                    "enum": ["listele", "onayla", "reddet"],
                    "description": "Yapilacak islem: listele, onayla veya reddet.",
                },
                "oneri_id": {
                    "type": "integer",
                    "description": "Onaylanacak veya reddedilecek kaydin ID'si (onayla/reddet icin zorunlu).",
                },
                "kullanici_notu": {
                    "type": "string",
                    "description": "kullanıcinin onay veya ret gerekcesi / notu.",
                },
                "hedef_anahtar": {
                    "type": "string",
                    "description": "Gozlem onaylanip hafizaya yazilirken kullanilacak ozel anahtar.",
                },
                "hedef_kulvar": {
                    "type": "string",
                    "enum": KULVARLAR,
                    "description": "Is kuyruguna terfi edecek oneri icin hedef kulvar (varsayilan: sistem).",
                },
                "kanal_kodu": {
                    "type": "string",
                    "description": "Icerik fikri onaylandiginda eklenecek hedef kanal kodu (varsayilan: kanal1_ig).",
                },
            },
            "required": ["karar"],
        },
    },
    {
        "name": "is_yonet",
        "description": (
            "Orkestrasyon is kuyruguna yeni gorev ekler veya mevcut gorevi gunceller. "
            "Capraz model denetimi zorunludur: ureten rol kendi isini denetleyemez."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "is_id": {
                    "type": "integer",
                    "description": "Guncellenecek mevcut isin ID'si; yeni is icin bos birakilir.",
                },
                "kulvar": {
                    "type": "string",
                    "enum": KULVARLAR,
                    "description": "Isin kulvari (para her zaman en ust onceliktir).",
                },
                "baslik": {
                    "type": "string",
                    "description": "Kisa gorev basligi.",
                },
                "brif": {
                    "type": "string",
                    "description": "Gorevin kapsami ve yapilacaklar brifi.",
                },
                "kabul_olcutleri": {
                    "type": "string",
                    "description": "Gorevin bitti sayilmasi icin dogrulanabilir olcutler.",
                },
                "atanan_rol": {
                    "type": "string",
                    "description": "Isi yapacak rol: fable_sef, opus_isci, sonnet_isci (varsayilan), haiku_isci, opus_denetci, kullanici. Eski rol adlari kabul edilir, uyari doner.",
                },
                "denetci_rol": {
                    "type": "string",
                    "description": "Isi denetleyecek farkli rol (verilmezse opus_denetci; atanan kullanici ise fable_sef).",
                },
                "oncelik": {
                    "type": "integer",
                    "description": "Oncelik derecesi (1 en yuksek; varsayilan: 2).",
                },
                "durum": {
                    "type": "string",
                    "enum": ["sirada", "calisiyor", "denetimde", "bekliyor_kullanici", "konusulacak", "bitti", "park"],
                    "description": "Isin guncel durumu.",
                },
                "cikti_yolu": {
                    "type": "string",
                    "description": "Uretilen dosya veya cikti yolu.",
                },
                "denetim_notu": {
                    "type": "string",
                    "description": "Denetci hukmu veya revize notu.",
                },
                "kaynak_oturum_id": {
                    "type": "string",
                    "description": "Isi ekleyen veya guncelleyen aktif oturum kimligi (kendi oturum degisikligini ayirt etmek icin).",
                },
                "kaynak_ortam": {
                    "type": "string",
                    "enum": ["antigravity", "claude_code", "codex", "bilinmiyor"],
                    "description": "Isi ekleyen veya guncelleyen calisma ortami (opsiyonel).",
                },
                "raf": {
                    "type": "string",
                    "enum": list(db.RAFLAR) + [""],
                    "description": "Isin rafi (kulvardan bagimsiz konu rafi); bos string rafi bosaltir.",
                },
            },
        },
    },
    {
        "name": "is_listele",
        "description": (
            "Orkestrasyon kuyrugundaki isleri listeler. "
            "Siralama kurali geregi her zaman once para kulvari isleri ustte gelir."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "kulvar": {
                    "type": "string",
                    "enum": KULVARLAR,
                    "description": "Belirli bir kulvarla filtrele (opsiyonel).",
                },
                "durum": {
                    "type": "string",
                    "enum": ["sirada", "calisiyor", "denetimde", "bekliyor_kullanici", "konusulacak", "bitti", "park"],
                    "description": "Belirli bir durumla filtrele (opsiyonel).",
                },
                "atanan_rol": {
                    "type": "string",
                    "description": "Belirli bir atanan role gore filtrele (opsiyonel).",
                },
                "raf": {
                    "type": "string",
                    "description": "Raf adiyla filtrele (opsiyonel); rafsiz isler icin '(bos)'. Raflar: " + ", ".join(db.RAFLAR),
                },
                "limit": {
                    "type": "integer",
                    "description": "En fazla dondurulecek is sayisi (varsayilan: 25).",
                },
            },
        },
    },
    {
        "name": "icerik_borusu",
        "description": (
            "Coklu kanal ve video uretim hattini yonetir. "
            "islem='listele' ile icerikleri goruntuler, 'kanal_kaydet' ile kanal ekler/gunceller, "
            "'icerik_kaydet' ile tohumdan yayina icerik adimlarini kaydeder."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "islem": {
                    "type": "string",
                    "enum": ["listele", "kanal_kaydet", "icerik_kaydet"],
                    "description": "Yapilacak boru hatti islemi.",
                },
                "icerik_id": {
                    "type": "integer",
                    "description": "Guncellenecek icerik ID'si (icerik_kaydet icin opsiyonel).",
                },
                "kanal_kodu": {
                    "type": "string",
                    "description": "Kanal kodu (orn. kanal1_ig, kanal2_ig, kanal1_yt).",
                },
                "ad": {
                    "type": "string",
                    "description": "Kanal gorunen adi (kanal_kaydet icin).",
                },
                "platform": {
                    "type": "string",
                    "description": "Platform adi (orn. web, mobil, x).",
                },
                "format": {
                    "type": "string",
                    "description": "Icerik formati (varsayilan: short).",
                },
                "durum": {
                    "type": "string",
                    "description": "Kanal durumu (varsayilan: aktif).",
                },
                "takvim_kurali": {
                    "type": "string",
                    "description": "Kanalin paylasim ritmi veya takvim kurali.",
                },
                "kimlik_ozeti": {
                    "type": "string",
                    "description": "Kanalin ton ve gorsel kimlik ozeti.",
                },
                "ses_profili": {
                    "type": "string",
                    "description": "Kanalda kullanilan ses klonu / anlatim profili.",
                },
                "baslik": {
                    "type": "string",
                    "description": "Icerik basligi (icerik_kaydet icin).",
                },
                "kaynak_tohum": {
                    "type": "string",
                    "description": "Icerigin ciktigi kaynak fikir, dosya veya olay.",
                },
                "asama": {
                    "type": "string",
                    "enum": ["tohum", "kanca_secimi", "senaryo", "senaryo_denetim", "ses_whisper", "gorsel_kurgu", "gorsel_denetim", "yayina_hazir", "yayinlandi"],
                    "description": "Icerigin uretim hatti asamasi (varsayilan: tohum).",
                },
                "kancalar_json": {
                    "type": "string",
                    "description": "Secilen veya denenen kancalarin JSON metni.",
                },
                "senaryo_yolu": {
                    "type": "string",
                    "description": "Senaryo dosyasinin yolu.",
                },
                "ses_yolu": {
                    "type": "string",
                    "description": "Ses dosyasinin yolu.",
                },
                "video_yolu": {
                    "type": "string",
                    "description": "Video dosyasinin yolu.",
                },
                "denetci_hukmu": {
                    "type": "string",
                    "description": "Icerik hakkindaki denetci veya kullanıcı hukmu.",
                },
                "planlanan_yayin_zamani": {
                    "type": "string",
                    "description": "Planlanan yayin tarih/saati (ISO formati).",
                },
            },
            "required": ["islem"],
        },
    },
    {
        "name": "oturum_nabiz",
        "description": (
            "Oturumun mesaj/token sayacini gunceller ve ne zaman yeni oturuma gecilecegini "
            "(300k/50 tur yumusak devir, 400k/75 tur sert devir, >60 dk mola ve >=10 tur bedava devir) bildirir. tur_artis=0 salt okurdur: kayit yaratmaz."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "oturum_id": {
                    "type": "string",
                    "description": "Takip edilen benzersiz oturum kimligi.",
                },
                "ortam": {
                    "type": "string",
                    "enum": ["antigravity", "claude_code", "codex", "bilinmiyor"],
                    "description": "Oturumun calistigi ortam (varsayilan: bilinmiyor).",
                },
                "model": {
                    "type": "string",
                    "description": "Oturumu yuruten model adi (varsayilan: bilinmiyor).",
                },
                "tur_artis": {
                    "type": "integer",
                    "description": "Bu adimda eklenecek tur sayisi (varsayilan: 1).",
                },
                "tahmini_token": {
                    "type": "integer",
                    "description": "Oturumun guncel tahmini toplam token kullanimi (varsayilan: 0).",
                },
            },
            "required": ["oturum_id"],
        },
    },
]


def _int_veya(a, anahtar, varsayilan):
    deger = a.get(anahtar)
    return varsayilan if deger is None else int(deger)


def _formatla(sonuc):
    if isinstance(sonuc, str):
        return sonuc
    return json.dumps(sonuc, ensure_ascii=False, indent=2)


def _liste(a, anahtar):
    deger = a.get(anahtar)
    if deger is None:
        return None
    if isinstance(deger, str):
        return [p.strip() for p in deger.split(",") if p.strip()]
    return list(deger)


def _oturum_kimligi(a):
    """kaynak_oturum_id verilmediyse claude atasindan bulunan oturum kimligini kullanir (bulunamazsa bos)."""
    verilen = (a.get("kaynak_oturum_id") or "").strip()
    if verilen:
        return verilen
    try:
        return db.oturum_id_bul_ata()
    except Exception:
        return ""


def cagri(ad, a):
    _db_tazele()
    if ad == "beyin_durum_ozeti":
        return db.beyin_durum_ozeti(
            konu_ipucu=a.get("konu_ipucu", ""),
            ortam=a.get("ortam") or "bilinmiyor",
            oturum_id=a.get("oturum_id", ""),
            simdi_iso=a.get("simdi_iso", ""),
        )
    if ad == "hafiza_yaz":
        return db.hafiza_yaz(
            anahtar=a["anahtar"],
            kategori=a["kategori"],
            icerik=a["icerik"],
            kaynak_model=a.get("kaynak_model", "sistem"),
            kanit=a.get("kanit", ""),
            neden=a.get("neden", ""),
            kaynak_oturum_id=_oturum_kimligi(a),
            kaynak_ortam=a.get("kaynak_ortam", ""),
            konu=a.get("konu", ""),
            eziyor=_liste(a, "eziyor"),
            kalsin=_liste(a, "kalsin"),
            gecerlilik_bitis=a.get("gecerlilik_bitis", ""),
            suresiz=bool(a.get("suresiz", False)),
            yeni_konu=bool(a.get("yeni_konu", False)),
            beklenen_zaman=a.get("beklenen_zaman", ""),
        )
    if ad == "hafiza_ez":
        return db.hafiza_ez(
            anahtarlar=_liste(a, "anahtarlar"),
            neden=a.get("neden", ""),
            yerine_gecen=a.get("yerine_gecen", ""),
            kaynak_model=a.get("kaynak_model", "sistem"),
        )
    if ad == "hafiza_geri_al":
        if a.get("arsiv_id") is None:
            raise ValueError("arsiv_id zorunludur")
        return db.hafiza_geri_al(int(a["arsiv_id"]), ezeni_ez=bool(a.get("ezeni_ez", False)))
    if ad == "islenmemis_gec":
        if a.get("id") is None:
            raise ValueError("id zorunludur")
        return db.islenmemis_gec(int(a["id"]), a.get("neden", ""))
    if ad == "limit_yaz":
        if a.get("yuzde_haftalik") is None:
            raise ValueError("yuzde_haftalik zorunludur")
        return db.limit_yaz(
            yuzde_haftalik=a["yuzde_haftalik"],
            yuzde_5saat=a.get("yuzde_5saat"),
            not_=a.get("not", ""),
        )
    if ad == "hafiza_ara":
        return db.hafiza_ara(
            sorgu=a.get("sorgu", ""),
            kategori=a.get("kategori", ""),
            arsiv_dahil=bool(a.get("arsiv_dahil", False)),
            limit=_int_veya(a, "limit", 15),
        )
    if ad == "gozlem_veya_oneri_ekle":
        return db.gozlem_veya_oneri_ekle(
            tur=a["tur"],
            kategori=a["kategori"],
            baslik=a["baslik"],
            detay=a["detay"],
            ureten_model=a["ureten_model"],
            dayanak_veri=a.get("dayanak_veri", ""),
        )
    if ad == "oneri_izin_isle":
        karar = a["karar"]
        if karar == "listele":
            return db.oneri_listele()
        if karar in ("onayla", "reddet"):
            if a.get("oneri_id") is None:
                raise ValueError("onayla veya reddet karari icin oneri_id zorunludur")
            return db.oneri_izin_isle(
                oneri_id=int(a["oneri_id"]),
                karar=karar,
                kullanici_notu=a.get("kullanici_notu", ""),
                hedef_anahtar=a.get("hedef_anahtar", ""),
                hedef_kulvar=a.get("hedef_kulvar", "sistem"),
                kanal_kodu=a.get("kanal_kodu", "kanal1_ig"),
            )
        raise ValueError("gecersiz karar: listele, onayla veya reddet olmali")
    if ad == "is_yonet":
        oncelik = a.get("oncelik")
        return db.is_ekle_veya_guncelle(
            is_id=a.get("is_id"),
            kulvar=a.get("kulvar"),
            baslik=a.get("baslik"),
            brif=a.get("brif"),
            kabul_olcutleri=a.get("kabul_olcutleri"),
            atanan_rol=a.get("atanan_rol"),
            denetci_rol=a.get("denetci_rol"),
            oncelik=None if oncelik is None else int(oncelik),
            durum=a.get("durum"),
            cikti_yolu=a.get("cikti_yolu"),
            denetim_notu=a.get("denetim_notu"),
            kaynak_oturum_id=_oturum_kimligi(a),
            kaynak_ortam=a.get("kaynak_ortam", ""),
            raf=a.get("raf"),
        )
    if ad == "is_listele":
        return db.is_listele(
            raf=a.get("raf", ""),
            kulvar=a.get("kulvar", ""),
            durum=a.get("durum", ""),
            atanan_rol=a.get("atanan_rol", ""),
            limit=_int_veya(a, "limit", 25),
        )
    if ad == "icerik_borusu":
        islem = a["islem"]
        if islem == "listele":
            return db.icerik_listele(
                kanal_kodu=a.get("kanal_kodu", ""),
                asama=a.get("asama", ""),
                limit=_int_veya(a, "limit", 20),
            )
        if islem == "kanal_kaydet":
            kod = a.get("kanal_kodu", "")
            if not kod:
                raise ValueError("kanal_kaydet islemi icin kanal_kodu zorunludur")
            return db.kanal_ekle_veya_guncelle(
                kod=kod,
                ad=a.get("ad"),
                platform=a.get("platform"),
                format=a.get("format"),
                durum=a.get("durum"),
                takvim_kurali=a.get("takvim_kurali"),
                kimlik_ozeti=a.get("kimlik_ozeti"),
                ses_profili=a.get("ses_profili"),
            )
        if islem == "icerik_kaydet":
            return db.icerik_ekle_veya_guncelle(
                icerik_id=a.get("icerik_id"),
                kanal_kodu=a.get("kanal_kodu"),
                baslik=a.get("baslik"),
                kaynak_tohum=a.get("kaynak_tohum"),
                asama=a.get("asama"),
                kancalar_json=a.get("kancalar_json"),
                senaryo_yolu=a.get("senaryo_yolu"),
                ses_yolu=a.get("ses_yolu"),
                video_yolu=a.get("video_yolu"),
                denetci_hukmu=a.get("denetci_hukmu"),
                planlanan_yayin_zamani=a.get("planlanan_yayin_zamani"),
            )
        raise ValueError("gecersiz islem: listele, kanal_kaydet veya icerik_kaydet olmali")
    if ad == "oturum_nabiz":
        return db.oturum_nabiz(
            oturum_id=a["oturum_id"],
            ortam=a.get("ortam") or "bilinmiyor",
            model=a.get("model") or "bilinmiyor",
            tur_artis=_int_veya(a, "tur_artis", 1),
            tahmini_token=_int_veya(a, "tahmini_token", 0),
        )
    raise ValueError(f"bilinmeyen arac: {ad}")


_YAZAN_ARACLAR = frozenset(
    {"hafiza_yaz", "hafiza_ez", "hafiza_geri_al", "is_yonet", "islenmemis_gec", "icerik_borusu", "oneri_izin_isle"}
)


def _kasa_yenile():
    """Beyne yazan araçtan sonra kasa aynasını tazeler (içerik değişmediyse dosyaya dokunmaz); hata sızmaz."""
    try:
        if os.environ.get("MERKEZ_BEYIN_DB") or os.environ.get("MERKEZ_KASA_AYNA") == "0":
            if not os.environ.get("MERKEZ_KASA_KLASORU"):
                return
        import kasa_kopru

        kasa_kopru.hata_logla(kasa_kopru.yenile(), "mcp")
    except Exception:
        pass


def main():
    rin = io.TextIOWrapper(sys.stdin.buffer, encoding="utf-8")
    rout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", newline="\n")
    for satir in rin:
        if not satir.strip():
            continue
        try:
            q = json.loads(satir)
        except Exception:
            continue
        i, m = q.get("id"), q.get("method", "")
        if i is None:
            continue
        try:
            if m == "initialize":
                s = {
                    "protocolVersion": (q.get("params") or {}).get("protocolVersion", "2024-11-05"),
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "merkez-beyin", "version": "1.1.0"},
                }
            elif m == "tools/list":
                s = {"tools": TOOLS}
            elif m == "tools/call":
                p = q["params"]
                metin = _formatla(cagri(p["name"], p.get("arguments") or {}))
                if p["name"] in _YAZAN_ARACLAR:
                    _kasa_yenile()
                s = {"content": [{"type": "text", "text": metin}]}
            elif m == "ping":
                s = {}
            else:
                rout.write(
                    json.dumps(
                        {"jsonrpc": "2.0", "id": i, "error": {"code": -32601, "message": "yok"}},
                        ensure_ascii=False,
                    )
                    + "\n"
                )
                rout.flush()
                continue
            r = {"jsonrpc": "2.0", "id": i, "result": s}
        except Exception as e:
            r = {
                "jsonrpc": "2.0",
                "id": i,
                "result": {"isError": True, "content": [{"type": "text", "text": str(e)}]},
            }
        rout.write(json.dumps(r, ensure_ascii=False) + "\n")
        rout.flush()


if __name__ == "__main__":
    main()
