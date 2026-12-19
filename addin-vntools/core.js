// ==================== VNTOOLS PRO - CORE VIETNAMESE ENGINE ====================
const VnToolsCore = (() => {
  const CHU_SO = ["không", "một", "hai", "ba", "bốn", "năm", "sáu", "bảy", "tám", "chín"];
  const DON_VI_NHOM = ["", "nghìn", "triệu", "tỷ", "nghìn tỷ", "triệu tỷ"];

  function docBaSo(baso, coHangTram) {
    let tram = Math.floor(baso / 100);
    let chuc = Math.floor((baso % 100) / 10);
    let donvi = baso % 10;
    let kq = "";

    if (tram === 0 && chuc === 0 && donvi === 0) return "";
    if (coHangTram || tram > 0) {
      kq += CHU_SO[tram] + " trăm ";
      if (chuc === 0 && donvi !== 0) kq += "linh ";
    }
    if (chuc !== 0 && chuc !== 1) {
      kq += CHU_SO[chuc] + " mươi";
      if (chuc === 0 && donvi !== 0) kq += " linh";
    }
    if (chuc === 1) kq += " mười";

    switch (donvi) {
      case 1:
        kq += (chuc !== 0 && chuc !== 1) ? " mốt" : " một";
        break;
      case 4:
        kq += (chuc !== 0 && chuc !== 1) ? " tư" : " bốn";
        break;
      case 5:
        kq += (chuc === 0) ? " năm" : " lăm";
        break;
      default:
        if (donvi !== 0) kq += " " + CHU_SO[donvi];
        break;
    }
    return kq.trim();
  }

  function docSo(so, donVi = "đồng", hauTo = "chẵn") {
    if (so === null || so === undefined || so === "") return "";
    let num = typeof so === "number" ? so : parseFloat(String(so).replace(/,/g, "").trim());
    if (isNaN(num)) return "";

    let isNegative = num < 0;
    num = Math.abs(num);
    let phanNguyen = Math.floor(num);
    let phanThapPhan = Math.round((num - phanNguyen) * 100);

    if (phanNguyen === 0 && phanThapPhan === 0) {
      return `Không ${donVi}`.trim();
    }

    let nhom = [];
    let temp = phanNguyen;
    if (temp === 0) {
      nhom.push(0);
    } else {
      while (temp > 0) {
        nhom.push(temp % 1000);
        temp = Math.floor(temp / 1000);
      }
    }

    let kq = [];
    for (let i = nhom.length - 1; i >= 0; i--) {
      let val = nhom[i];
      if (val > 0) {
        let coHangTram = i < nhom.length - 1;
        let text = docBaSo(val, coHangTram);
        let dv = DON_VI_NHOM[i % DON_VI_NHOM.length];
        kq.push((text + (dv ? " " + dv : "")).trim());
      }
    }

    let res = kq.join(" ").replace(/\s+/g, " ").trim();
    if (!res) res = "không";
    if (isNegative) res = "Âm " + res;
    res = res.charAt(0).toUpperCase() + res.slice(1);

    if (phanThapPhan > 0) {
      res += ` phẩy ${docBaSo(phanThapPhan, false)} ${donVi}`.trim();
    } else {
      res += donVi ? ` ${donVi}` : "";
      if (hauTo) res += ` ${hauTo}`;
    }
    return res.replace(/\s+/g, " ").trim();
  }

  function boDau(str) {
    if (str === null || str === undefined) return "";
    return String(str)
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .replace(/đ/g, "d")
      .replace(/Đ/g, "D");
  }

  function toProperCase(str) {
    return String(str || "")
      .toLowerCase()
      .replace(/(^|\s)\S/g, l => l.toUpperCase());
  }

  function toSentenceCase(str) {
    const s = String(str || "").trim().toLowerCase();
    return s ? s.charAt(0).toUpperCase() + s.slice(1) : "";
  }

  function cleanSpaces(str) {
    return String(str || "").replace(/[\r\n]+/g, " ").replace(/\s+/g, " ").trim();
  }

  // TCVN3 (ABC) -> Unicode mapping
  const TCVN3_CHARS = "µ¸¶·¹¨»¾¼½Æ©ÇÊÈÉË®ÌÐÎÏÑªÒÕÓÔÖ×ÝØÜÞßãáâä«åèæçé¬êíëìîïóñòô­õøö÷ùúýûüþ¡¢£¤¥¦§";
  const UNICODE_TCVN3 = "àáảãạăằắẳẵặâầấẩẫậđèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữựỳýỷỹỵĂÂĐÊÔƠƯ";

  function tcvn3ToUnicode(str) {
    if (!str) return "";
    let out = "";
    for (const ch of String(str)) {
      const idx = TCVN3_CHARS.indexOf(ch);
      out += idx >= 0 ? UNICODE_TCVN3[idx] : ch;
    }
    return out;
  }

  // VNI-Windows -> Unicode mapping (common two-char & single-char sequences)
  const VNI_MAP = [
    ["aê", "ă"], ["AÊ", "Ă"], ["aâ", "â"], ["AÂ", "Â"], ["eâ", "ê"], ["EÂ", "Ê"],
    ["oâ", "ô"], ["OÂ", "Ô"], ["ô", "ơ"], ["Ô", "Ơ"], ["uư", "ư"], ["UƯ", "Ư"],
    ["ñ", "đ"], ["Ñ", "Đ"],
    ["aø", "à"], ["aù", "á"], ["aû", "ả"], ["aõ", "ã"], ["aï", "ạ"],
    ["AØ", "À"], ["AÙ", "Á"], ["AÛ", "Ả"], ["AÕ", "Ã"], ["AÏ", "Ạ"],
    ["eø", "è"], ["eù", "é"], ["eû", "ẻ"], ["eõ", "ẽ"], ["eï", "ẹ"],
    ["EØ", "È"], ["EÙ", "É"], ["EÛ", "Ẻ"], ["EÕ", "Ẽ"], ["EÏ", "Ẹ"],
    ["ì", "ì"], ["í", "í"], ["æ", "ỉ"], ["ó", "ĩ"], ["ò", "ị"],
    ["Ì", "Ì"], ["Í", "Í"], ["Æ", "Ỉ"], ["Ó", "Ĩ"], ["Ò", "Ị"],
    ["oø", "ò"], ["où", "ó"], ["oû", "ỏ"], ["oõ", "õ"], ["oï", "ọ"],
    ["OØ", "Ò"], ["OÙ", "Ó"], ["OÛ", "Ỏ"], ["OÕ", "Õ"], ["OÏ", "Ọ"],
    ["uø", "ù"], ["uù", "ú"], ["uû", "ủ"], ["uõ", "ũ"], ["uï", "ụ"],
    ["UØ", "Ù"], ["UÙ", "Ú"], ["UÛ", "Ủ"], ["UÕ", "Ũ"], ["UÏ", "Ụ"],
    ["yø", "ỳ"], ["yù", "ý"], ["yû", "ỷ"], ["yõ", "ỹ"], ["î", "ỵ"]
  ];

  function vniToUnicode(str) {
    if (!str) return "";
    let s = String(str);
    for (const [k, v] of VNI_MAP) {
      s = s.split(k).join(v);
    }
    return s;
  }

  function tachHoTen(fullName) {
    const clean = cleanSpaces(fullName);
    if (!clean) return { hoDem: "", ten: "" };
    const parts = clean.split(" ");
    if (parts.length === 1) return { hoDem: "", ten: parts[0] };
    const ten = parts.pop();
    return { hoDem: parts.join(" "), ten };
  }

  return {
    docSo,
    boDau,
    toProperCase,
    toSentenceCase,
    cleanSpaces,
    tcvn3ToUnicode,
    vniToUnicode,
    tachHoTen
  };
})();

if (typeof window !== "undefined") {
  window.VnToolsCore = VnToolsCore;
}
