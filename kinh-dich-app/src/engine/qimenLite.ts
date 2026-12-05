import { BRANCHES, solarLongitude } from "./lunarCanChi.ts";

// 8 Cửa Kỳ Môn theo vòng Bát Quái Lạc Thư (Khảm 1 -> Cấn 8 -> Chấn 3 -> Tốn 4 -> Ly 9 -> Khôn 2 -> Đoài 7 -> Càn 6)
const RING_PALACES = [
  { palace: 1, dir: "Bắc (Khảm)" },
  { palace: 8, dir: "Đông Bắc (Cấn)" },
  { palace: 3, dir: "Đông (Chấn)" },
  { palace: 4, dir: "Đông Nam (Tốn)" },
  { palace: 9, dir: "Nam (Ly)" },
  { palace: 2, dir: "Tây Nam (Khôn)" },
  { palace: 7, dir: "Tây (Đoài)" },
  { palace: 6, dir: "Tây Bắc (Càn)" },
];

const EIGHT_GATES = [
  { name: "Hưu Môn", type: "Cát", desc: "Nghỉ ngơi, gặp quý nhân, hòa giải, cầu tài ổn định" },
  { name: "Sinh Môn", type: "Đại Cát", desc: "Kinh doanh, cầu tài, đầu tư, động thổ, sinh trưởng" },
  { name: "Thương Môn", type: "Hung", desc: "Cạnh tranh, đòi nợ, săn bắt; dễ va chạm" },
  { name: "Đỗ Môn", type: "Bình", desc: "Ẩn nấp, nghiên cứu kỹ thuật, bảo mật, bế tắc nếu cầu tiến" },
  { name: "Cảnh Môn", type: "Bình", desc: "Văn thư, thi cử, truyền thông, yến tiệc; phòng hỏa/khẩu thiệt" },
  { name: "Tử Môn", type: "Đại Hung", desc: "Kỵ xuất hành, khởi sự; chỉ hợp an táng, kết thúc" },
  { name: "Kinh Môn", type: "Hung", desc: "Kiện tụng, tranh luận, lo âu, biến động bất ngờ" },
  { name: "Khai Môn", type: "Đại Cát", desc: "Khai trương, xuất hành, nhậm chức, ký kết, mở rộng" },
];

export function calcQimenEightGates(year: number, month: number, day: number, hourBranchIdx: number) {
  const lon = solarLongitude(year, month, day, 12, 7);
  // Dương Độn: Đông Chí (270°) -> Hạ Chí (90°); Âm Độn: Hạ Chí (90°) -> Đông Chí (270°)
  const isYangDun = lon >= 270 || lon < 90;
  const dayOffset = Math.floor(lon / 15) + day;
  const startIdx = ((dayOffset + hourBranchIdx) % 8 + 8) % 8;

  const gatesByDir = RING_PALACES.map((rp, i) => {
    const gIdx = isYangDun ? (i + startIdx) % 8 : (((startIdx - i) % 8) + 8) % 8;
    return {
      direction: rp.dir,
      gate: EIGHT_GATES[gIdx],
    };
  });

  const bestDirs = gatesByDir.filter((g) => g.gate.type.includes("Cát"));
  return {
    dunType: isYangDun ? "Dương Độn" : "Âm Độn",
    hourBranch: BRANCHES[hourBranchIdx],
    bestDirs,
    gatesByDir,
  };
}
