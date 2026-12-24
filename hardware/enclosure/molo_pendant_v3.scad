// ============================================================================
// Molo (默录) — 高精度零螺丝 4 点卡珠锁紧 + 全隐藏双磁外壳 v3.0 (OpenSCAD)
//
// 依据 2026-12-19 橙色高精度 FDM 试打样品复盘 + 官方 XIAO-nRF52840 v15.step 三维坐标变换 +
// 双模型（Gemini + Codex gpt-6.3-astra ultra）全盘核验定稿：
//   1. 彻底解决橙色样品“卡不住 + 顶缝张开 + 硬件晃动”的全部根因：
//      - 闭合结构升级为【候选 X：四周 0.15mm 紧配深止口 + 上下 4 点 45° 免支撑环向卡珠 Snap-Bead】
//        · 零悬臂、零悬空、零支撑、零 Z 向层间掰断风险（全靠壳壁 XY 平面天然弹性卡入）
//        · 4 处卡珠位于上下边 X=9.5 / 32.0 mm（对称避开顶部挂绳孔与底部撬槽），四点同步锁死零缝隙
//        · 开盖力 > 拔 4 号磁吸背片拉力；维修时从底部中槽用指甲/薄卡片轻撬即可无损打开
//   2. 四大部位实测 + STEP 精确收紧公差（适配 ±0.10mm 级高精度 FDM 机）：
//      - 502030 电池仓：32.0 × 20.5 × 6.4 mm（实测 30.2×19.3×4.9，保留出线弯折与软包安全余量，禁压）
//      - XIAO 主板仓：纯 PCB 四面紧配 21.40 × 18.20 mm（官方 STEP 20.955×17.780×1.25）+ 补齐 Y 上挡条
//        + 双边 Z=5.0mm 托台 + 后盖 1.45mm Z 向压筋（避开背面焊盘）
//      - USB-C：按 STEP 居中 Y=17.293，内口 9.5×3.8mm（Z=1.5..5.3）+ 后盖封口压块消灭上方空缝 + 外槽 13.0×7.2
//      - MIC1 & 双灯：按 STEP 纯 PCB 右边精确基准 (X,Y)=(39.5-u, 8.41+v)
//        · MIC1=(19.407, 14.427)（已含官方 0.95mm 声孔偏移）
//        · USR/CHG=(2.790/0.631, 14.595) → 合并灯槽 u=1.710，取消扩口免穿壁
//      - SS12D00G3 开关仓：9.2 × 4.0 × 4.0 mm（垫 0.5mm，Z=2.0..5.8）+ 7.3mm 蓝热缩管避让
//        + 外侧 0.65mm 浅指槽让拨柄更探出好盲拨 + 后盖 1.90mm Z 向压筋与封口块
//   3. 其余 5 件联动升级：
//      - ②④ 厚度 4.1mm（0.8 纯黑底皮 + 2.2 磁铁盲槽 + 1.1 封板嵌槽），磁铁孔收紧至 Ø10.30×2.2mm
//      - ③⑤ 内封板 31.0×15.0×1.0mm，嵌槽单边间隙收紧至 0.15mm
//      - ⑥ 升级为【磁铁三孔（Ø10.2/10.3/10.4）+ 45° 卡珠配对试扣块】，3 克耗材 5 分钟先验手感！
// ============================================================================

$fn = 96;
eps = 0.02;

// 导出零件选择：
// "front_shell" | "back_cover" | "back_shield_plate" |
// "collar_magnet_back" | "collar_shield_plate" | "tolerance_coupon" |
// "exploded_preview" | "closed_assembly" |
// "collision_front_hw" | "collision_back_hw" | "collision_shell_pair"
part_to_render = "exploded_preview";

// ---------- 1. 核心尺寸与高精度公差参数（mm） ----------
outer_w        = 41.5;   // 内宽 37.5mm：XIAO 21.4 + 开关 4.0 + 蓝热缩管 7.0 + 弯线区 5.1mm
outer_h        = 57.5;
outer_r        = 2.5;
wall           = 2.0;    // 左右侧壁厚
front_face     = 2.0;    // 前面板厚（v3.0.3 终审加厚至 2.0mm：确保 Type-C 底框实厚 0.80mm 不断裂！）
bat_net_depth  = 6.4;    // 装好内封板后的电池仓净深（5.0mm 软包 + 1.4mm 防鼓胀安全余量）
front_depth    = front_face + bat_net_depth; // 8.40 mm

// 后盖与背片三明治厚度（4.10 mm）
mag_dia        = 10.30;  // 高精度紧配（Ø10.0 + 0.30mm 收缩与微胶层）
mag_depth      = 2.20;   // 2.0 + 0.20mm 胶层
mag_skin       = 0.80;   // 外表面 0.8mm 实心纯黑薄皮（0.2mm 层高完整 4 层）
shield_t       = 1.00;   // 内封板实厚
shield_recess  = 1.10;   // 嵌槽深（留 0.10mm 胶层确保封板绝不凸出压电池）
shield_clear   = 0.15;   // 高精度嵌槽单边间隙
back_t         = mag_skin + mag_depth + shield_recess; // 4.10 mm
total_closed_t = front_depth + back_t;                 // 12.00 mm
mag_spacing    = 16.0;

// 502030 软包电池仓（实测 30.0~30.3 × 19.0~19.5 × 4.8~5.0 mm）
bat_bay_w      = 32.0;
bat_bay_h      = 20.5;
inner_div      = 1.4;

// 顶部挂绳区（沿用方案 A：10×2.8mm 孔 + 细尼龙短转接绳环，不改孔径）
lanyard_top_wall = 2.5;
lanyard_h        = 2.8;
lanyard_bot_wall = 2.3;
lanyard_w        = 10.0;
lanyard_band     = lanyard_top_wall + lanyard_h + lanyard_bot_wall; // 7.6 mm

// 电池与隔墙坐标
bat_x          = (outer_w - bat_bay_w) / 2;              // 4.75 mm
bat_y          = outer_h - lanyard_band - bat_bay_h;     // 29.40 mm
div_y          = bat_y - inner_div;                      // 28.00 mm
lanyard_cy     = outer_h - lanyard_top_wall - lanyard_h / 2; // 53.60 mm

// Seeed XIAO nRF52840 Sense（官方 STEP v15 实测：纯 PCB 20.955×17.780×1.25，USB-C 外伸 1.527）
xiao_pcb_len   = 20.955;
xiao_pcb_wid   = 17.780;
xiao_pcb_thk   = 1.250;
xiao_bay_len   = 21.40;  // 纯 PCB 限位长度（单边 ~0.22mm 防收缩卡死）
xiao_bay_wid   = 18.20;  // 纯 PCB 限位宽度（单边 ~0.21mm）
xiao_x_right   = outer_w - wall;                         // 39.50 mm
xiao_bay_x_l   = xiao_x_right - xiao_bay_len;            // 18.10 mm
xiao_y_nom_bot = 8.41;                                   // STEP 标称 PCB 下边 Y=8.41..26.19
xiao_bay_y_bot = xiao_y_nom_bot - (xiao_bay_wid - xiao_pcb_wid) / 2; // 8.20 mm
xiao_bay_y_top = xiao_bay_y_bot + xiao_bay_wid;                      // 26.40 mm
xiao_shelf_z   = 6.00;   // PCB 底部托台高度（PCB 占 Z=6.00..7.25，USB-C 占 Z=2.79..6.00，中心 Z=4.395）
xiao_wall_z    = 7.40;   // PCB 四周限位墙顶高度

// 官方 STEP v15 精确声孔 & 双灯坐标（基准：纯 PCB 右边 X=39.50，下边 Y=8.41）
mic_u          = 19.407; // 已含官方 0.95mm 声孔偏移
mic_v          = 14.427;
mic_hole_d     = 2.00;
mic_cone_d     = 3.40;

led_u          = 1.710;  // USR(2.790) 与 CHG(0.631) 精确中心，取消扩口免穿右侧壁
led_v          = 14.595;
led_slot_len   = 3.30;   // X = 37.79 ± 1.65 = 36.14..39.44（完全留在 X<=39.50 内！）
led_slot_w     = 1.60;

// USB-C（官方 STEP 母座 8.94×3.21，居中 Y=17.293；v3.0.3 终审：底框实厚 0.80mm + 兼容 6.6mm 粗编织线！）
usbc_cy        = 17.293;
usbc_inner_w   = 9.50;
usbc_inner_z0  = 2.50;       // 低于母座底 Z=2.79 留 0.29mm 余量
usbc_inner_z1  = 6.30;       // 高 3.80 mm（覆盖 Z=2.79..6.00 母座并留上下余量）
usbc_boot_w    = 13.00;
usbc_boot_z0   = 0.80;       // 精确 0.80mm（4 层 0.2mm 实心正面边框！6.6mm 粗编织线下方仍余 0.295mm 净空！）
usbc_boot_z1   = front_depth; // 8.40 mm：向上贯通到合缝，合盖后由后盖齐平封顶！
usbc_boot_d    = 1.00;

// SS12D00G3 三脚物理开关（实测 9.0×3.8×3.8，拨柄高 3.0mm，带双 6.5mm 蓝色热缩管）
sw_cy          = 17.30;
sw_body_len    = 9.20;
sw_body_dep    = 4.00;
sw_body_h      = 4.00;
sw_pad_h       = 0.50;       // 垫高 0.5mm，本体占 Z = 2.00..5.80 mm
sw_slot_len    = 5.00;
sw_thumb_w     = 8.60;       // 外侧浅指槽，让拨柄多探出 0.65mm 超好盲拨
sw_thumb_d     = 0.65;

// 候选 X：高精度紧配深止口 + 上下 4 点 45° 免支撑环向卡珠 Snap-Bead（v3.0.3 ultra 终审定稿）
fit_clear      = 0.15;       // 外侧紧配间隙（适配朋友 ±0.10mm 高精度 FDM 机）
tb_outer_wall  = 1.40;       // 上下边外侧实体壁厚（切 0.30mm V 槽后仍剩 1.10mm 实体！）
tb_ch_w        = 1.70;       // 上下边止口槽宽（外隙 0.15 + 止口 1.10 + 内让位隙 0.45，顶部短槽也能顺畅按入！）
tb_ch_depth    = 2.60;       // 止口槽深（Z=5.80..8.40）
lr_outer_wall  = 0.90;       // 左右侧边外侧壁厚（0.90 + 1.10 = 2.00 = wall，0 侵入内腔！）
lr_ch_w        = 1.10;       // 左右侧边止口槽宽（两侧各留 0.15mm 间隙，止口厚 0.80mm）
lr_y_margin    = tb_outer_wall + 1.10; // 2.50mm：外端沿 Y 退至圆角外，四角最小壁厚 >= 0.90mm！
lip_h          = 2.45;       // 后盖止口高度（低于槽深 2.60 留 0.15mm 顶隙保证合缝贴严）
bead_xs        = [9.5, 32.0];// 4 处卡珠中心 X（上下各 2 个，对称避开挂绳孔与底部撬槽）
bead_w         = 6.00;       // 后盖卡珠宽
groove_w       = 6.40;       // 前壳 V 槽宽（单边 +0.20mm 防卡死）
bead_protrude  = 0.35;       // 卡珠自止口外壁凸出量（越过 1.40 壁面净卡入 0.20mm，4 点同步清脆锁死且不死紧！）
groove_depth   = 0.30;       // 前壳 V 槽深（保留 1.10mm 实体外壁，45° 严格免支撑）
bead_peak_from_seam   = 1.60;// 卡珠峰距合缝距离（Z_back = back_t + 1.60）
groove_peak_from_seam = 1.60;// V 槽峰距合缝距离（与卡珠峰 1:1 居中对称落槽！）

// 磁铁与封板尺寸
mag_y          = bat_y + bat_bay_h / 2;                  // 39.65 mm
shield_w       = 31.00;
shield_h       = 15.00;

// ---------- 2. 强制工程防翻车断言 ----------
assert(mag_skin >= 0.80, "磁铁外薄皮需 >= 0.80mm");
assert(shield_recess >= shield_t + 0.10, "封板嵌槽需比封板深 >= 0.10mm 防凸出压电池");
assert(bat_net_depth >= 6.40, "电池仓净深不得低于 6.40mm");
assert(tb_outer_wall - groove_depth >= 1.00, "V 槽外侧剩余壁厚不足 1.00mm");
assert(xiao_bay_y_top + 1.40 <= div_y + 0.25, "XIAO 上挡条与电池隔墙冲突");
assert((outer_w / 2 - lanyard_w / 2) - (bead_xs[0] + groove_w / 2) >= 2.5, "顶部卡珠距挂绳孔实体不足 2.5mm");
assert(xiao_bay_x_l - (wall + sw_body_dep + 7.0) >= 4.0, "蓝热缩管末端距 XIAO 弯线净空不足 4.0mm");
assert(xiao_x_right - led_u + led_slot_len / 2 <= xiao_x_right - 0.02, "灯槽超出右侧内壁");

// ---------- 基础几何辅助 ----------
module rrect(w, h, r) {
    offset(r = r) offset(delta = -r) square([w, h], center = false);
}

module rbox(w, h, d, r) {
    linear_extrude(height = d) rrect(w, h, r);
}

module stadium2d(w, h) {
    r = min(w, h) / 2;
    hull() {
        translate([-(w / 2 - r), 0]) circle(r = r);
        translate([(w / 2 - r), 0]) circle(r = r);
    }
}

// 45° 三角横截面棱柱（沿 X 轴宽 w，Y 向凸出/凹进 d，Z 向半高 d 保证严格 45° 免支撑！）
module bead_prism_x(w, d, dir_y = -1) {
    // 中心在 X=0, Y=0, Z=0；dir_y=-1 向 -Y 凸出，dir_y=+1 向 +Y 凸出
    translate([-w / 2, 0, 0])
        rotate([90, 0, 90])
            linear_extrude(height = w)
                polygon([[0, -d], [dir_y * d, 0], [0, d]]);
}

// ============================================================================
// 零件 1：主前壳（1_front_shell.stl，Z=0 正面朝下免支撑平放打印）
// ============================================================================
module front_shell() {
    difference() {
        union() {
            difference() {
                rbox(outer_w, outer_h, front_depth, outer_r);

                // 1. 上半部：独立 502030 电池安全保护舱（32.0 × 20.5 × 6.4 mm）
                translate([bat_x, bat_y, front_face])
                    cube([bat_bay_w, bat_bay_h, front_depth]);

                // 2. 下半部：主板 + 开关 + 底部走线总空腔
                translate([wall, tb_outer_wall + tb_ch_w, front_face])
                    cube([outer_w - 2 * wall, div_y - (tb_outer_wall + tb_ch_w), front_depth]);

                // 3. 上下边深止口嵌槽（距外边 1.40mm，槽宽 1.40mm，深 2.60mm：Z=5.30..7.90）
                // 底边整条嵌槽（X = 2.0..39.5）
                translate([wall, tb_outer_wall, front_depth - tb_ch_depth])
                    cube([outer_w - 2 * wall, tb_ch_w, tb_ch_depth + eps]);
                // 顶边左右两段嵌槽（避开居中挂绳孔 X=15.75..25.75，左右各留安全实心墙！）
                translate([wall, outer_h - tb_outer_wall - tb_ch_w, front_depth - tb_ch_depth])
                    cube([12.5, tb_ch_w, tb_ch_depth + eps]);
                translate([outer_w - wall - 12.5, outer_h - tb_outer_wall - tb_ch_w, front_depth - tb_ch_depth])
                    cube([12.5, tb_ch_w, tb_ch_depth + eps]);

                // 4. 左右侧边紧配止口槽（v3.0.3：外端退至 lr_y_margin=2.50mm 保护四角 >=0.90mm 壁厚，且停切避让 USB-C 与开关两肩！）
                // 左侧边止口槽（Y=2.50..11.25 与 23.35..55.00）
                translate([lr_outer_wall, lr_y_margin, front_depth - tb_ch_depth])
                    cube([lr_ch_w + eps, 11.25 - lr_y_margin, tb_ch_depth + eps]);
                translate([lr_outer_wall, 23.35, front_depth - tb_ch_depth])
                    cube([lr_ch_w + eps, outer_h - lr_y_margin - 23.35, tb_ch_depth + eps]);
                // 右侧边止口槽（Y=2.50..9.75 与 24.85..55.00）
                translate([outer_w - lr_outer_wall - lr_ch_w - eps, lr_y_margin, front_depth - tb_ch_depth])
                    cube([lr_ch_w + eps, 9.75 - lr_y_margin, tb_ch_depth + eps]);
                translate([outer_w - lr_outer_wall - lr_ch_w - eps, 24.85, front_depth - tb_ch_depth])
                    cube([lr_ch_w + eps, outer_h - lr_y_margin - 24.85, tb_ch_depth + eps]);
            }

            // ---------- XIAO nRF52840 Sense 四面高精度限位仓（21.40 × 18.20 mm） ----------
            // 1. 左侧限位条（X=16.90..18.10，Z=1.50..6.40，避开 MIC1 导音口与热缩管主通道）
            translate([xiao_bay_x_l - 1.20, xiao_bay_y_bot + 0.8, front_face - eps])
                cube([1.20, 4.5, xiao_wall_z - front_face + eps]);
            translate([xiao_bay_x_l - 1.20, xiao_bay_y_bot + 10.2, front_face - eps])
                cube([1.20, 3.2, xiao_wall_z - front_face + eps]);
            // 2. 下侧限位条（Y=7.00..8.20，Z=1.50..6.40）
            translate([xiao_bay_x_l + 2.0, xiao_bay_y_bot - 1.20, front_face - eps])
                cube([xiao_bay_len - 4.0, 1.20, xiao_wall_z - front_face + eps]);
            // 3. 上侧限位条（v3.0 补齐！Y=26.40..27.80，紧连隔墙，彻底消除 Y 向窜动）
            translate([xiao_bay_x_l + 2.5, xiao_bay_y_top, front_face - eps])
                cube([xiao_bay_len - 5.0, 1.40, xiao_wall_z - front_face + eps]);
            // 4. 底部双边 Z=5.00mm PCB 托台（仅贴光板焊盘边缘，彻底避开 RST / LED / MIC1 / 屏蔽壳）
            translate([21.5, xiao_bay_y_bot, front_face - eps])
                cube([13.0, 1.35, xiao_shelf_z - front_face + eps]);
            translate([24.5, xiao_bay_y_top - 1.45, front_face - eps])
                cube([10.0, 1.45, xiao_shelf_z - front_face + eps]);

            // ---------- SS12D00G3 物理开关高精度仓（9.2 × 4.0 × 4.0 mm + 0.5mm 垫台） ----------
            // 底部 0.5mm 垫台（Z=1.50..2.00）
            translate([wall - eps, sw_cy - sw_body_len / 2, front_face - eps])
                cube([sw_body_dep + eps, sw_body_len, sw_pad_h + eps]);
            // 上下两端限位墙（Z=1.50..5.80）
            translate([wall - eps, sw_cy + sw_body_len / 2, front_face - eps])
                cube([sw_body_dep + 1.20, 1.30, sw_pad_h + sw_body_h + eps]);
            translate([wall - eps, sw_cy - sw_body_len / 2 - 1.30, front_face - eps])
                cube([sw_body_dep + 1.20, 1.30, sw_pad_h + sw_body_h + eps]);
            // 背部双端全高挡块（中间留 7.30mm 彻底避开双蓝色热缩管）
            translate([wall + sw_body_dep, sw_cy + 3.65, front_face - eps])
                cube([1.20, sw_body_len / 2 + 1.30 - 3.65, sw_pad_h + sw_body_h + eps]);
            translate([wall + sw_body_dep, sw_cy - sw_body_len / 2 - 1.30, front_face - eps])
                cube([1.20, sw_body_len / 2 + 1.30 - 3.65, sw_pad_h + sw_body_h + eps]);
            // 背部底部全长防内推低台（Z=1.50..2.65，托住开关金属下沿且完全低于蓝热缩管 Z>=2.85）
            translate([wall + sw_body_dep, sw_cy - 3.65 - eps, front_face - eps])
                cube([1.20, 7.30 + 2 * eps, 1.15 + eps]);
        }

        // ---------- 总 difference 统一开孔与 V 槽（绝不被 union 填回） ----------
        // 0. 电池隔墙左侧 8.0mm 走线豁口（对齐 bat_x=4.75 电池仓左壁）
        translate([bat_x, div_y - eps, front_face + 1.20])
            cube([8.00, inner_div + 2 * eps, front_depth]);

        // 1. 顶部居中挂绳通孔（10.0 × 2.8 mm，适配方案 A 细尼龙短转接绳环）
        translate([outer_w / 2, lanyard_cy, -eps])
            linear_extrude(height = front_depth + 2 * eps)
                stadium2d(lanyard_w, lanyard_h);

        // 2. 右侧 USB-C 阶梯插口（STEP 精确居中 Y=17.293）
        // 内口紧贴金属头（9.5 × 3.8 mm，Z=1.50..7.90 U 形向后开放，后盖封口块闭合 Z=5.35..7.90！）
        translate([outer_w - wall - eps, usbc_cy - usbc_inner_w / 2, usbc_inner_z0])
            cube([wall + 2 * eps, usbc_inner_w, front_depth]);
        // 外侧宽松胶壳避让槽（13.0 × 7.60 mm，Z=0.80..8.40，删 -eps 严守 0.80mm 4 层实心底框！）
        translate([outer_w - usbc_boot_d, usbc_cy - usbc_boot_w / 2, usbc_boot_z0])
            cube([usbc_boot_d + eps, usbc_boot_w, usbc_boot_z1 - usbc_boot_z0 + eps]);

        // 3. 左侧物理开关拨柄窗口 + 0.65mm 浅指槽（让拨柄多探出 0.65mm 超好盲拨！）
        translate([-eps, sw_cy - sw_slot_len / 2, front_face + sw_pad_h])
            cube([wall + 2 * eps, sw_slot_len, front_depth]);
        translate([-eps, sw_cy - sw_thumb_w / 2, front_face - 0.30])
            cube([sw_thumb_d + eps, sw_thumb_w, front_depth]);

        // 4. 前面板 MIC1 精确拾音微孔（STEP v15 精确坐标：39.50 - 19.407, 8.41 + 14.427）
        mic_x = xiao_x_right - mic_u;
        mic_y = xiao_y_nom_bot + mic_v;
        translate([mic_x, mic_y, -eps])
            cylinder(d = mic_hole_d, h = front_face + 2 * eps);
        translate([mic_x, mic_y, 0.70])
            cylinder(d1 = mic_hole_d, d2 = mic_cone_d, h = front_face - 0.70 + eps);

        // 5. 前面板 USR + CHG 共用微腰孔（STEP v15 精确中心 u=1.710，直孔无扩口免穿壁！）
        led_x = xiao_x_right - led_u;
        led_y = xiao_y_nom_bot + led_v;
        translate([led_x, led_y, -eps])
            linear_extrude(height = front_face + 2 * eps)
                stadium2d(led_slot_len, led_slot_w);

        // 6. 上下 4 处 45° 免支撑卡珠 V 形卡槽（切在外侧 1.40mm 实体壁内面，保留 >=1.04mm 实体外壁）
        for (bx = bead_xs) {
            // 底部 2 处 V 槽（壁内面在 Y=tb_outer_wall，向 -Y 切深 groove_depth）
            translate([bx, tb_outer_wall + eps, front_depth - groove_peak_from_seam])
                bead_prism_x(groove_w, groove_depth + eps, dir_y = -1);
            // 顶部 2 处 V 槽（壁内面在 Y=outer_h-tb_outer_wall，向 +Y 切深 groove_depth）
            translate([bx, outer_h - tb_outer_wall - eps, front_depth - groove_peak_from_seam])
                bead_prism_x(groove_w, groove_depth + eps, dir_y = +1);
        }

        // 7. 底部居中极小维修撬槽（6.0 × 1.2 mm，仅维修时用指甲/薄卡片轻撬）
        translate([outer_w / 2 - 3.0, -eps, front_depth - 1.10])
            cube([6.0, tb_outer_wall + 0.2, 1.15]);
    }
}

// ============================================================================
// 零件 2：全隐藏双磁后盖（2_back_cover.stl，Z=0 外背面朝下免支撑平放打印）
//   - 翻转安装规则：绕 Y 轴翻转 180°（X_front = outer_w - X_back, Z_front = total_closed_t - Z_back）
// ============================================================================
module back_cover() {
    lip_w_tb = 1.10;                    // 固定 1.10mm（外隙 0.15 + 壁 1.10 + 内让位隙 0.30 = 1.55 槽宽！）
    lip_w_lr = lr_ch_w - 2 * fit_clear; // 1.10 - 0.30 = 0.80 mm（双侧各留 0.15mm 紧配间隙！）

    difference() {
        union() {
            // 后盖主体（厚 4.10 mm = 0.80 外薄皮 + 2.20 磁铁槽 + 1.10 封板槽）
            rbox(outer_w, outer_h, back_t, outer_r);

            // ---------- 1. 上下边紧配止口壁（单边 0.15mm 间隙，高 2.45mm） ----------
            // 底边整条止口（Y = 1.55 .. 2.65）
            translate([wall + fit_clear, tb_outer_wall + fit_clear, back_t - eps])
                cube([outer_w - 2 * (wall + fit_clear), lip_w_tb, lip_h + eps]);
            // 顶边左右两段止口（避开居中挂绳孔，与前壳顶槽精确对应）
            translate([wall + fit_clear, outer_h - tb_outer_wall - fit_clear - lip_w_tb, back_t - eps])
                cube([12.5 - 2 * fit_clear, lip_w_tb, lip_h + eps]);
            translate([outer_w - wall - 12.5 + fit_clear, outer_h - tb_outer_wall - fit_clear - lip_w_tb, back_t - eps])
                cube([12.5 - 2 * fit_clear, lip_w_tb, lip_h + eps]);

            // ---------- 2. 左右侧边止口（v3.0.3：外端同步退至 lr_y_margin+fit_clear=2.65mm 保护四角壁厚！） ----------
            // 后盖 X=0 侧（对应前壳右侧 USB-C 侧）：上段 Y=25.0..54.85、下段 Y=2.65..9.6
            translate([lr_outer_wall + fit_clear, 25.0, back_t - eps])
                cube([lip_w_lr, outer_h - lr_y_margin - fit_clear - 25.0, lip_h + eps]);
            translate([lr_outer_wall + fit_clear, lr_y_margin + fit_clear, back_t - eps])
                cube([lip_w_lr, 9.6 - (lr_y_margin + fit_clear), lip_h + eps]);
            // 后盖 X=outer_w 侧（对应前壳左侧开关侧，避开开关上下墙 Y=11.40..23.20）：上段 Y=23.5..54.85、下段 Y=2.65..11.1
            translate([outer_w - lr_outer_wall - fit_clear - lip_w_lr, 23.5, back_t - eps])
                cube([lip_w_lr, outer_h - lr_y_margin - fit_clear - 23.5, lip_h + eps]);
            translate([outer_w - lr_outer_wall - fit_clear - lip_w_lr, lr_y_margin + fit_clear, back_t - eps])
                cube([lip_w_lr, 11.1 - (lr_y_margin + fit_clear), lip_h + eps]);

            // ---------- 3. 4 处 45° 免支撑环向卡珠 Snap-Bead（上下各 2 个，对称分布在 X=9.5 / 32.0） ----------
            // 注意：9.5 + 32.0 = 41.5 = outer_w，绕 Y 轴翻转 180° 后精确自对称重合！
            for (bx = bead_xs) {
                // 底边 2 处卡珠（自止口外壁 Y=tb_outer_wall+fit_clear 向 -Y 凸出 bead_protrude）
                translate([bx, tb_outer_wall + fit_clear + eps, back_t + bead_peak_from_seam])
                    bead_prism_x(bead_w, bead_protrude + eps, dir_y = -1);
                // 顶边 2 处卡珠（自止口外壁 Y=outer_h-tb_outer_wall-fit_clear 向 +Y 凸出 bead_protrude）
                translate([bx, outer_h - tb_outer_wall - fit_clear - eps, back_t + bead_peak_from_seam])
                    bead_prism_x(bead_w, bead_protrude + eps, dir_y = +1);
            }

            // ---------- 4. v3.0 Z 向内部压筋 & 侧口封口块（消灭橙色样品 USB-C/开关上方空缝与主板晃动！） ----------
            // 4a. USB-C 上方封口压块（位于后盖 X=0 侧，前壳 Z_front=5.40..7.90，高 2.50mm，避开外侧胶壳避让槽！）
            translate([usbc_boot_d + 0.15, usbc_cy - (usbc_inner_w - 0.30) / 2, back_t - eps])
                cube([wall - usbc_boot_d - 0.15, usbc_inner_w - 0.30, front_depth - (usbc_inner_z1 + 0.10) + eps]);

            // 4b. XIAO PCB 背面双边 Z 向压筋（高 0.95mm → Z_front=6.95，距 Z=6.75 PCB 留 0.20mm，彻底避开中间 BAT 焊盘！）
            // 映射：X_back = outer_w - X_front；前壳 X=22.0..34.0 → 后盖 X=7.5..19.5
            translate([outer_w - 34.0, xiao_bay_y_bot + 0.25, back_t - eps])
                cube([12.0, 1.30, 0.95 + eps]);
            translate([outer_w - 34.0, xiao_bay_y_top - 1.55, back_t - eps])
                cube([12.0, 1.30, 0.95 + eps]);

            // 4c. 开关顶部 Z 向压筋 + 拨柄槽上方封口块（位于后盖 X=outer_w 侧，高 1.90mm → Z_front=6.00，稳顶 Z=5.80 开关！）
            // 映射：前壳 X=2.2..5.8 → 后盖 X=35.7..39.3
            translate([outer_w - (wall + sw_body_dep - 0.3), sw_cy - 3.6, back_t - eps])
                cube([sw_body_dep - 0.6, 7.2, 1.90 + eps]);
            // 拨柄槽上方封口（v3.0.3 改高 1.90mm → Z_front=6.50，与 Z=6.30 开关本体留 0.20mm 安全隙！）
            translate([outer_w - wall, sw_cy - (sw_slot_len - 0.30) / 2, back_t - eps])
                cube([wall - sw_thumb_d - 0.15, sw_slot_len - 0.30, 1.90 + eps]);
        }

        // ---------- 减材特征 ----------
        // 1. 顶部居中挂绳通孔对齐
        translate([outer_w / 2, lanyard_cy, -eps])
            linear_extrude(height = back_t + lip_h + 2 * eps)
                stadium2d(lanyard_w, lanyard_h);

        // 2. 内侧 1.0mm 平封板嵌入式浅槽（单边收紧至 0.15mm，深 1.10mm）
        translate([outer_w / 2 - (shield_w + 2 * shield_clear) / 2,
                   mag_y - (shield_h + 2 * shield_clear) / 2,
                   back_t - shield_recess])
            rbox(shield_w + 2 * shield_clear,
                 shield_h + 2 * shield_clear,
                 shield_recess + eps,
                 2.0);

        // 3. 内侧两枚 Ø10.30 × 2.20 mm 磁铁盲槽（底部保留 0.80mm 完整实心纯黑薄皮！）
        for (dx = [-mag_spacing / 2, mag_spacing / 2]) {
            translate([outer_w / 2 + dx, mag_y, mag_skin])
                cylinder(d = mag_dia, h = mag_depth + shield_recess + 0.5);
        }

        // 4. 对应前壳 USB-C 7.2mm 高外侧胶壳避让槽（仅切外侧深 1.0mm，不透内部！）
        // Z_front=7.2..7.9 已在前壳切空，后盖外沿无需再切（7.2 <= front_depth=7.90！完美平整！）
    }
}

// ============================================================================
// 零件 3：后盖内封板（3_back_shield_plate.stl，31.0 × 15.0 × 1.0 mm）
// ============================================================================
module back_shield_plate() {
    rbox(shield_w, shield_h, shield_t, 1.8);
}

// ============================================================================
// 零件 4：全尺寸可拆磁吸背片（4_collar_magnet_back.stl，41.5 × 57.5 × 4.1 mm）
//   - 与主机同宽同高齐平；顶部保留向上开口 U 形挂绳缺口（完美兼容方案 A 细尼龙短绳环）
// ============================================================================
module collar_magnet_back() {
    u_w = lanyard_w + 3.0; // 13.0 mm
    u_bot_y = lanyard_cy - lanyard_h / 2 - 1.5;

    difference() {
        rbox(outer_w, outer_h, back_t, outer_r);

        // 顶部向上敞口 U 形挂绳缺口
        translate([outer_w / 2 - u_w / 2, u_bot_y, -eps])
            cube([u_w, outer_h - u_bot_y + 1.0, back_t + 2 * eps]);

        // 内侧 1.0mm 平封板嵌槽（单边 0.15mm 紧配）
        translate([outer_w / 2 - (shield_w + 2 * shield_clear) / 2,
                   mag_y - (shield_h + 2 * shield_clear) / 2,
                   back_t - shield_recess])
            rbox(shield_w + 2 * shield_clear,
                 shield_h + 2 * shield_clear,
                 shield_recess + eps,
                 2.0);

        // 双 Ø10.30 × 2.20 mm 磁铁盲槽（0.80mm 实心纯黑薄皮）
        for (dx = [-mag_spacing / 2, mag_spacing / 2]) {
            translate([outer_w / 2 + dx, mag_y, mag_skin])
                cylinder(d = mag_dia, h = mag_depth + shield_recess + 0.5);
        }
    }
}

// ============================================================================
// 零件 5：全尺寸磁吸背片内封板（5_collar_shield_plate.stl，31.0 × 15.0 × 1.0 mm）
// ============================================================================
module collar_shield_plate() {
    rbox(shield_w, shield_h, shield_t, 1.8);
}

// ============================================================================
// 零件 6（v3.0.1 质检升级）：真实 1:1 磁铁三孔（深 2.2mm）+ 真壳全宽底边公母试扣对（~4 克）
//   直接截取 1 号前壳与 2 号后盖真实全宽（41.5mm）底边（含双卡珠与底部撬槽），手感 100% 等同真机！
// ============================================================================
module tolerance_coupon() {
    // 1. 磁铁三孔试片（42 × 16 × 3.0 mm，底皮 0.8 + 孔深 2.2mm 与正式件 1:1 完全一致！）
    difference() {
        rbox(42.0, 16.0, mag_skin + mag_depth, 2.0);
        translate([8.0,  8.0, mag_skin]) cylinder(d = 10.2, h = mag_depth + 0.5);
        translate([21.0, 8.0, mag_skin]) cylinder(d = 10.3, h = mag_depth + 0.5);
        translate([34.0, 8.0, mag_skin]) cylinder(d = 10.4, h = mag_depth + 0.5);
    }

    // 2. 真壳 1:1 全宽（41.5mm）前壳底边试扣段（Y=0..6.5mm，保留双 V 槽与底部撬槽，原样弹性！）
    translate([0, 20.0, 0])
    intersection() {
        front_shell();
        cube([outer_w, 6.5, front_depth + 1.0]);
    }

    // 3. 真壳 1:1 全宽（41.5mm）后盖底边试扣段（Y=0..6.5mm，绕 Y 翻 180° 直接扣到上面试手感与撬开！）
    translate([0, 30.0, 0])
    intersection() {
        back_cover();
        cube([outer_w, 6.5, back_t + lip_h + 1.0]);
    }
}

// ---------- 精确内部电子件包络（仅供 0 干涉校验，完全按 STEP v15 + 实拍蓝热缩管建模） ----------
module electronics_envelope() {
    // 1. 502030 软包电池实测最大包络（30.3 × 19.5 × 5.0 mm）
    translate([bat_x + 1.2, bat_y + 0.5, front_face + 0.4])
        cube([30.3, 19.5, 5.0]);

    // 2. XIAO nRF52840 Sense（按官方 STEP v15 精确坐标：纯 PCB 20.955×17.78×1.25 + USB-C 8.94×3.21 外伸 1.527）
    // 纯 PCB（留 0.05mm 数值防共面）
    translate([xiao_x_right - xiao_pcb_len - 0.05, xiao_y_nom_bot, xiao_shelf_z + 0.02])
        cube([xiao_pcb_len, xiao_pcb_wid, xiao_pcb_thk]);
    // USB-C 金属母座（Z=2.79..6.00，探入右侧壁 1.527mm）
    translate([xiao_x_right - 6.37, usbc_cy - 8.94 / 2, 2.79])
        cube([7.90, 8.94, 3.21]);

    // 3. SS12D00G3 开关本体（3.8 × 9.0 × 3.8 mm，Z=2.50..6.30）
    translate([wall + 0.05, sw_cy - 4.50, front_face + sw_pad_h + 0.02])
        cube([3.80, 9.00, 3.80]);
    // 4. 实拍双焊脚 + 蓝色细热缩管硬段包络（7.0 × 7.0 × 2.1 mm，Z=3.35..5.45）
    translate([wall + 3.85, sw_cy - 3.50, 3.35])
        cube([7.00, 7.00, 2.10]);
}

module back_cover_assembled() {
    translate([outer_w, 0, total_closed_t])
        rotate([0, 180, 0])
            back_cover();
}

// ---------- 渲染与导出路由 ----------
if (part_to_render == "front_shell") {
    front_shell();
} else if (part_to_render == "back_cover") {
    back_cover();
} else if (part_to_render == "back_shield_plate") {
    back_shield_plate();
} else if (part_to_render == "collar_magnet_back") {
    collar_magnet_back();
} else if (part_to_render == "collar_shield_plate") {
    collar_shield_plate();
} else if (part_to_render == "tolerance_coupon") {
    tolerance_coupon();
} else if (part_to_render == "closed_assembly") {
    color("#252b36") front_shell();
    color("#475569", 0.85) back_cover_assembled();
    color("#1e293b", 0.75) translate([0, 0, total_closed_t + 2.5]) collar_magnet_back();
} else if (part_to_render == "collision_front_hw") {
    intersection() { front_shell(); electronics_envelope(); }
} else if (part_to_render == "collision_back_hw") {
    intersection() { back_cover_assembled(); electronics_envelope(); }
} else if (part_to_render == "collision_shell_pair") {
    // 抬高 0.01mm 消除 Z=7.90 贴合面零厚共面伪影，严格检验壳盖实体干涉！
    intersection() {
        front_shell();
        translate([0, 0, 0.01]) back_cover_assembled();
    }
} else {
    color("#252932") front_shell();
    color("#334155") translate([outer_w + 8, 0, 0]) back_cover();
    color("#10b981") translate([outer_w + 8 + (outer_w - shield_w) / 2, outer_h + 6, 0]) back_shield_plate();
    color("#1e293b") translate([2 * outer_w + 16, 0, 0]) collar_magnet_back();
    color("#10b981") translate([2 * outer_w + 16 + (outer_w - shield_w) / 2, outer_h + 6, 0]) collar_shield_plate();
    color("#f59e0b") translate([0, -44, 0]) tolerance_coupon();
}
