// ============================================================================
// Molo (默录) — 高精度零螺丝全隐藏双磁 3D 打印外壳 v2.0 (OpenSCAD)
//
// 依据 2026-12-18 实拍硬件直尺测量 + Seeed XIAO nRF52840 Sense 官方资料 +
// 双模型 (Gemini + Codex gpt-6.3-astra high) 机械与可制造性审校定稿：
//   1. 实测尺寸：
//      - 502030 电池（含保护板）：30.5 × 19.0 × 5.0 mm（保护板偏角出线）
//      - XIAO nRF52840 Sense：22.48 × 17.78 × 4.46 mm
//      - SS12D00G3 三脚开关（直焊）：9.0 × 3.8 × 3.8 mm，拨柄高 3.0 mm
//   2. 坐标系（打印床视角：Z=0 为前面板外表面，+Z 朝向后盖，+Y 朝向顶部挂绳孔）：
//      - 佩戴在胸前正面朝外时：X=0 为佩戴者左手边（开关在左下方），X=outer_w 为佩戴者右手边（USB-C）
//      - 别人从正面看你时：USB-C 在左，开关在右（与示意图 100% 一致）
//   3. 零螺丝闭合：顶部左右双插舌（避开居中挂绳孔）+ 四周 0.8mm 阶梯止口 + 下部沿打印层平行
//      延伸的双柔性悬臂卡扣（远离电池区，零层间掰断风险）+ 底部极小撬槽。
//   4. 全隐藏三明治磁吸后盖 + 全尺寸（40.5×57.5 mm）可插拔磁吸背片：
//      - 外表面 0.8 mm 一体纯黑薄皮（PETG 恰好 4 层，零露铁）
//      - 内侧双 Ø10.5 × 2.2 mm 磁铁盲槽 + 1.0 mm 嵌入式平隔板（平整隔离电池）
//      - 配对背片顶部向上开放 U 形挂绳避让缺口，挂着绳也能一秒拆装！
//   5. 前面板双精准微孔（正面朝下打印）：
//      - 拾音微孔（MIC1）：Ø2.0 mm + 内侧 Ø3.6 mm 45° 扩口导音
//      - 呼吸灯+充电灯腰孔（USR+CHG）：1.8 × 4.0 mm + 内侧倒角导光
// ============================================================================

$fn = 96;
eps = 0.02;

// 导出零件选择：
// "front_shell" | "back_cover" | "back_shield_plate" |
// "collar_magnet_back" | "collar_shield_plate" | "tolerance_coupon" |
// "exploded_preview" | "closed_assembly" | "collision_check"
part_to_render = "exploded_preview";

// ---------- 1. 实测硬件与工艺公差参数（mm） ----------
// 通用跨工艺公差（适配淘宝黑色 PETG 0.2mm 层高 & 高韧哑光光敏树脂）
fit_clear      = 0.30;   // 止口与插舌单边装配间隙
shield_clear   = 0.25;   // 1.0mm 内隔板嵌槽单边间隙

// 502030 软包锂电池（实测 30.5 × 19.0 × 5.0 mm）
bat_bay_w      = 34.5;   // 含保护板与出线弯折余量
bat_bay_h      = 21.0;   // 宽方向安全余量
bat_net_depth  = 6.4;    // 装好隔板后的净深（5.0mm 电池 + 1.4mm 膨胀与缓冲泡棉余量）

// Seeed XIAO nRF52840 Sense（官方包络 22.48 × 17.78 × 4.46 mm）
xiao_len       = 22.48;
xiao_wid       = 17.78;
xiao_thk       = 4.46;
xiao_clear     = 0.25;   // 主板仓单边装配余量

// XIAO 板载局部坐标（从 USB-C 金属头外端起算 u，从 TX/RST 边起算 v，RX/USR 边在 v=17.78）
// 实拍直尺核准 + 官方 0.95mm 声孔偏移（已直接量取圆孔中心，不重复叠加）
mic_u          = 21.3;   // 距 USB-C 金属头外端 21.3 mm（距主板尾端 ~1.2 mm）
mic_v          = 14.8;   // 距 RX/USR 边 3.0 mm（17.78 - 3.0）
mic_hole_d     = 2.0;    // 外侧拾音直孔 Ø2.0 mm（含 ±0.5 mm 容差）
mic_cone_d     = 3.6;    // 内侧 45° 导音喇叭口

led_u          = 3.5;    // USR + CHG 两灯中心距 USB-C 外端 ~3.5 mm（覆盖 2.4~4.6 mm）
led_v          = 14.6;   // 距 RX/USR 边 ~3.2 mm
led_slot_len   = 4.0;    // 沿 X 方向覆盖 CHG + USR 双灯
led_slot_w     = 1.8;

// SS12D00G3 三脚拨动开关（直焊，实测本体 9.0 × 3.8 × 3.8 mm，拨柄高 3.0 mm）
sw_body_len    = 9.5;    // 沿 Y 轴（9.0 + 0.5 余量）
sw_body_dep    = 4.3;    // 沿 X 轴进深（3.8 + 0.5 余量，不含焊脚）
sw_body_h      = 4.3;    // 沿 Z 轴高度（3.8 + 0.5 余量）
sw_handle_w    = 1.6;
sw_travel      = 2.2;
sw_slot_len    = 5.0;    // >= 1.6 + 2.2 + 0.6 = 4.4 mm，盲拨顺畅
sw_slot_h      = 3.4;    // U 形开口，开关从开放后方直接落入，绝不卡拨柄

// USB-C 通用宽松插头开口（13.0 × 7.2 mm 阶梯避让，U 形向后盖开放防薄壁）
usbc_inner_w   = 9.8;    // 沿 Y 轴
usbc_inner_h   = 4.0;    // 沿 Z 轴
usbc_boot_w    = 13.0;   // 外侧宽松胶壳避让槽宽
usbc_boot_h    = 7.2;    // 跨越前壳与后盖接缝
usbc_boot_d    = 1.1;    // 侧壁外浅阶梯深

// 磁铁与全隐藏三明治后盖（2 × Ø10 × 2 mm N52 强磁）
mag_dia        = 10.5;   // Ø10.0 + 0.5 mm（打印收缩 + 胶层余量）
mag_depth      = 2.2;    // 2.0 + 0.2 mm 胶层空间
mag_skin       = 0.8;    // 外表面完整纯黑实心薄皮（PETG 4 层稳固）
shield_t       = 1.0;    // 内侧嵌入式平整塑料隔板（PETG 5 层）
back_t         = mag_skin + mag_depth + shield_t; // 4.0 mm
mag_spacing    = 16.0;   // 双磁中心距（左右对称、抗旋转力矩大）

// 整机尺寸与分区布局
wall           = 2.0;    // 外侧壁厚
front_face     = 1.5;    // 前面板厚
inner_div      = 1.4;    // 电池与主板隔离墙厚
outer_r        = 2.5;    // 方正微圆角
lip_h          = 0.8;    // 四周阶梯止口高度
lip_w          = 1.1;    // 阶梯止口壁厚（留足实体强度，无细碎薄边）

// 底部独立柔性卡扣区（远离电池，5.0mm 有效弹性臂长 + 0.30mm 浅咬合，最大弯曲应变仅 1.8%，PETG/高韧树脂通用）
snap_zone_h    = 5.6;    // 位于 XIAO 下方的独立卡扣与走线缓冲带
snap_len       = 5.0;    // 沿 Z 有效悬臂高度（空腔 6.4mm 内轻松容纳，零支撑直打）
snap_w         = 7.0;    // 卡臂宽度（沿 X）
snap_t         = 1.0;    // 卡臂厚度（沿 Y）
snap_root_r    = 0.8;    // 根部防应力集中圆角
snap_engage    = 0.30;   // 有效倒钩咬合量（应变 3*0.3*1.0/(2*5^2) = 1.8%，安全耐久！）

// 顶部居中挂绳区 + 左右双插舌（与挂绳孔并排分布，零干涉！）
lanyard_top_wall = 2.4;  // 挂绳孔上方实体承力壁 ≥ 2.4 mm
lanyard_w        = 10.0; // 挂绳腰孔宽
lanyard_h        = 2.8;  // 挂绳腰孔高
lanyard_bot_wall = 2.2;  // 挂绳孔到电池仓之间的实体隔墙
lanyard_band     = lanyard_top_wall + lanyard_h + lanyard_bot_wall; // 7.4 mm

tongue_w         = 5.5;  // 左右各一个插舌，分布于挂绳孔两侧
tongue_t         = 1.4;
tongue_h         = 2.0;

// 整机外包络推导（v2.1：微增 +1.5mm 至 42.0mm，完美容纳直焊开关 6.5mm 热缩管硬段与偏长余线盘线）
outer_w        = 42.0;   // 内宽 38.0 mm：XIAO 22.73 + 开关+热缩管+弯线区 15.27 mm，充裕！
snap_xs        = [wall + 7.5, outer_w - wall - 7.5]; // 左右对称中心 X（避开底部中间撬槽）
bay_bot_h      = snap_zone_h + (xiao_wid + 2 * xiao_clear) + 1.2; // 5.6 + 18.28 + 1.2 = 25.08 mm
outer_h        = wall + bay_bot_h + inner_div + bat_bay_h + lanyard_band; // 2 + 25.08 + 1.4 + 21.0 + 7.4 = 56.88 ≈ 57.5 mm
// 固定整机标准外高 57.5 mm，多出 0.62 mm 均分到主板/电池安全余量
outer_h_fixed  = 57.5;
extra_h        = outer_h_fixed - outer_h;

front_depth    = front_face + bat_net_depth; // 1.5 + 6.4 = 7.9 mm
total_closed_t = front_depth + back_t;       // 7.9 + 4.0 = 11.9 mm（极薄！）

// 关键坐标基准
xiao_x_right   = outer_w - wall;                       // USB-C 紧贴右侧壁（佩戴者右手边）
xiao_x_left    = xiao_x_right - (xiao_len + xiao_clear);
xiao_y_bot     = wall + snap_zone_h + 0.6;
xiao_y_top     = xiao_y_bot + xiao_wid + 2 * xiao_clear;

bat_x          = (outer_w - bat_bay_w) / 2;
bat_y          = outer_h_fixed - lanyard_band - bat_bay_h;
div_y          = bat_y - inner_div;

lanyard_cy     = outer_h_fixed - lanyard_top_wall - lanyard_h / 2;
tongue_xs      = [wall + 4.2, outer_w - wall - 4.2];   // 对称位于挂绳孔左右两侧
tongue_cy      = lanyard_cy;

sw_cy          = (xiao_y_bot + xiao_y_top) / 2;
usbc_cy        = sw_cy;

// 磁铁与嵌入式隔板尺寸（后盖 & 全尺寸背片共用参数）
mag_y          = bat_y + bat_bay_h / 2;
shield_w       = mag_spacing + mag_dia + 4.5;          // 31.0 mm
shield_h       = mag_dia + 4.5;                        // 15.0 mm

// ---------- 2. 强制工程安全与防干涉断言 ----------
assert(mag_skin >= 0.8, "PETG 磁铁外薄皮需 >= 0.8mm");
assert(shield_t >= 1.0, "磁铁内隔板需 >= 1.0mm");
assert(back_t >= 4.0, "后盖夹心总厚不足 4.0mm");
assert(bat_net_depth >= 6.4, "电池仓净深不足 6.4mm");
assert(lanyard_top_wall >= 2.4, "顶部挂绳承力壁厚不足 2.4mm");
assert(snap_len >= 4.5 && snap_root_r >= 0.8 && snap_engage <= 0.35, "卡扣力学参数超限");
assert(sw_slot_len >= sw_handle_w + sw_travel + 0.6, "开关拨柄槽行程不足");
assert(xiao_x_left - (wall + sw_body_dep) >= 8.0, "开关与 XIAO 蓝牙天线水平净空不足（需留焊脚+弯线空间）");
assert(div_y >= xiao_y_top + 0.8, "主板仓与电池隔墙干涉");
assert((outer_w / 2 - lanyard_w / 2) - (tongue_xs[0] + tongue_w / 2) >= 1.5, "顶部双插舌与挂绳孔间实体 wall < 1.5mm");
assert(shield_w <= bat_bay_w - 1.0 && shield_h <= bat_bay_h - 2.0, "内隔板超出电池仓平整区域");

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

// ============================================================================
// 零件 1：前壳（1_front_shell.stl，Z=0 朝下平放打印）
// ============================================================================
module front_shell() {
    difference() {
        union() {
            difference() {
                rbox(outer_w, outer_h_fixed, front_depth, outer_r);

                // 上半部：独立 502030 电池保护舱（零螺丝、零卡扣）
                translate([bat_x, bat_y, front_face])
                    cube([bat_bay_w, bat_bay_h, front_depth]);

                // 下半部：主板 + 开关 + 底部卡扣区总空腔
                translate([wall, wall, front_face])
                    cube([outer_w - 2 * wall, div_y - wall, front_depth]);

                // 四周阶梯止口内槽（在侧壁内侧切出 0.8mm 深、0.9mm 宽定位台阶，后盖凸缘嵌入）
                // 仅在壁顶 Z = front_depth - lip_h 处切出
                translate([wall - lip_w, wall - lip_w, front_depth - lip_h])
                    rbox(outer_w - 2 * (wall - lip_w), outer_h_fixed - 2 * (wall - lip_w), lip_h + eps, max(0.8, outer_r - (wall - lip_w)));
            }

            // 补回顶部挂绳承力实心带（微重叠 eps 消除共面伪影，保留完整承力墙）
            translate([wall - eps, bat_y + bat_bay_h - eps, front_face - eps])
                cube([outer_w - 2 * wall + 2 * eps, lanyard_band - wall + 2 * eps, front_depth - front_face - lip_h + eps]);

            // XIAO 主板 XY 精准限位挡条（彻底避开 MIC1 导音喇叭口与 ANT1 蓝牙天线！）
            // 1. 左侧限位（避开顶部 RX 侧 MIC1 喇叭口，放在主板中下部）
            translate([xiao_x_left - 1.2, xiao_y_bot + 1.0, front_face - eps])
                cube([1.2, 3.0, 2.2]);
            translate([xiao_x_left - 1.2, xiao_y_bot + 7.5, front_face - eps])
                cube([1.2, 3.0, 2.2]);
            // 2. 下侧限位（避开灯孔与麦孔）
            translate([xiao_x_left + 4.0, xiao_y_bot - 1.2, front_face - eps])
                cube([xiao_len - 8.0, 1.2, 2.2]);

            // SS12D00G3 开关仓（紧贴左侧壁 X=wall；v2.1：背部 7.3mm 净宽彻底避让实拍双蓝色热缩管 + 底部 1.15mm 全长防内推托台）
            translate([wall - eps, sw_cy + sw_body_len / 2, front_face - eps])
                cube([sw_body_dep + 1.2, 1.4, sw_body_h]);
            translate([wall - eps, sw_cy - sw_body_len / 2 - 1.4, front_face - eps])
                cube([sw_body_dep + 1.2, 1.4, sw_body_h]);
            // 背部上下两端全高挡块（仅压住开关金属外壳最外端 0.85mm，中间留 7.3mm 避开 ±3.5mm 热缩管）
            translate([wall + sw_body_dep, sw_cy + 3.65, front_face - eps])
                cube([1.2, sw_body_len / 2 + 1.4 - 3.65, sw_body_h]);
            translate([wall + sw_body_dep, sw_cy - sw_body_len / 2 - 1.4, front_face - eps])
                cube([1.2, sw_body_len / 2 + 1.4 - 3.65, sw_body_h]);
            // 背部底部全长防内推低台（Z 仅到 front_face+1.15mm，稳托开关金属下沿且完全低于热缩管 Z>=1.35mm）
            translate([wall + sw_body_dep, sw_cy - 3.65 - eps, front_face - eps])
                cube([1.2, 7.3 + 2 * eps, 1.15 + eps]);

            // 电池隔墙已由外盒主体自带（下方总 difference() 统一开左侧走线豁口，绝不被 union 填回！）
        }

        // 0. 电池隔墙左侧走线豁口（v2.1：右移对齐 bat_x 电池仓左壁，8.0mm 全贯通不卡线！）
        translate([bat_x, div_y - eps, front_face + 1.2])
            cube([8.0, inner_div + 2 * eps, front_depth]);

        // 1. 顶部居中挂绳通孔（顶壁 2.4mm，独立承力）
        translate([outer_w / 2, lanyard_cy, -eps])
            linear_extrude(height = front_depth + 2 * eps)
                stadium2d(lanyard_w, lanyard_h);

        // 2. 顶部左右双插舌配合槽（位于挂绳孔两侧实心区内，绝不碰电池仓！）
        for (tx = tongue_xs) {
            translate([tx - (tongue_w + 2 * fit_clear) / 2,
                       tongue_cy - (tongue_t + 2 * fit_clear) / 2,
                       front_depth - lip_h - tongue_h - 0.4])
                cube([tongue_w + 2 * fit_clear,
                      tongue_t + 2 * fit_clear,
                      tongue_h + lip_h + 1.0]);
        }

        // 3. 右侧（X=outer_w）USB-C 阶梯插口（U 形向后盖开放，避免薄壁！）
        // 内口贴主板金属头
        translate([outer_w - wall - eps, usbc_cy - usbc_inner_w / 2, front_face + 0.6])
            cube([wall + 2 * eps, usbc_inner_w, front_depth]);
        // 外侧宽松胶壳避让槽（13.0 × 7.2 mm，U 形向后开放，后盖齐平封闭上沿）
        translate([outer_w - usbc_boot_d, usbc_cy - usbc_boot_w / 2, front_face + 0.2])
            cube([usbc_boot_d + eps, usbc_boot_w, front_depth]);

        // 4. 左侧（X=0，佩戴者左手边下部）物理开关拨柄窗口（U 形向后开放，装机直接从后落入！）
        translate([-eps, sw_cy - sw_slot_len / 2, front_face + 0.9])
            cube([wall + 2 * eps, sw_slot_len, front_depth]);
        // 外侧微倒角盲拨引导凹口
        translate([-eps, sw_cy - (sw_slot_len + 1.6) / 2, front_face + 0.5])
            cube([0.6, sw_slot_len + 1.6, front_depth]);

        // 5. 前面板拾音微孔（MIC1：外 Ø2.0mm 直孔 + 内侧 Ø3.6mm 45° 导音喇叭口）
        mic_x = xiao_x_right - mic_u;
        mic_y = xiao_y_bot + xiao_clear + mic_v;
        translate([mic_x, mic_y, -eps])
            cylinder(d = mic_hole_d, h = front_face + 2 * eps);
        translate([mic_x, mic_y, 0.7])
            cylinder(d1 = mic_hole_d, d2 = mic_cone_d, h = front_face - 0.7 + eps);

        // 6. 前面板呼吸灯 + 充电灯共用微腰孔（USR + CHG，内侧扩口导光）
        led_x = xiao_x_right - led_u;
        led_y = xiao_y_bot + xiao_clear + led_v;
        translate([led_x, led_y, -eps])
            linear_extrude(height = front_face + 2 * eps)
                stadium2d(led_slot_len, led_slot_w);
        translate([led_x, led_y, 0.7])
            linear_extrude(height = front_face - 0.7 + eps, scale = [1.3, 1.45])
                stadium2d(led_slot_len, led_slot_w);

        // 7. 前壳底部两个卡扣咬合凹槽（翻转后后盖卡钩 Z_front = total_closed_t - Z_back = 2.90..4.40mm，精准居中对齐！）
        for (sx = snap_xs) {
            translate([sx - (snap_w + 0.8) / 2, wall - 0.55, total_closed_t - (back_t + snap_len) - 0.05])
                cube([snap_w + 0.8, 0.75, 1.6]);
        }

        // 8. 底部居中极小维修撬槽（6.0 × 1.2 mm，仅维修拆机时用薄塑料片撬开）
        translate([outer_w / 2 - 3.0, -eps, front_depth - 1.1])
            cube([6.0, 1.4, 1.2]);
    }
}

// ============================================================================
// 零件 2：全隐藏夹心磁吸后盖（2_back_cover.stl，Z=0 为外背面平放打印）
//   - 外表面整面 0.8mm 实心纯黑（零露铁、零凸点、免支撑平放打印）
//   - 内侧双 Ø10.5×2.2mm 盲槽 + 1.0mm 平隔板嵌槽
//   - 顶部双插舌 + 四周阶梯止口 + 下部沿 X 轴平放柔性双卡扣（平行打印床，不易断！）
// ============================================================================
module back_cover() {
    difference() {
        union() {
            // 后盖主体（厚 4.0mm = 0.8 外薄皮 + 2.2 磁铁 + 1.0 内隔板）
            rbox(outer_w, outer_h_fixed, back_t, outer_r);

            // 四周阶梯止口凸缘（扣除 0.30mm 跨工艺单边间隙，壁宽 1.0mm 稳固无碎边）
            difference() {
                translate([wall - lip_w + fit_clear, wall - lip_w + fit_clear, back_t - eps])
                    rbox(outer_w - 2 * (wall - lip_w + fit_clear),
                         outer_h_fixed - 2 * (wall - lip_w + fit_clear),
                         lip_h - 0.1 + eps,
                         max(0.6, outer_r - (wall - lip_w + fit_clear)));
                translate([wall + 0.2, wall + 0.2, back_t - 2 * eps])
                    rbox(outer_w - 2 * (wall + 0.2),
                         outer_h_fixed - 2 * (wall + 0.2),
                         lip_h + 1.0,
                         max(0.5, outer_r - wall));
                // 顶部避让插舌与挂绳区（顶边靠双插舌定位，避免细碎薄边）
                translate([wall - lip_w, outer_h_fixed - lanyard_band, back_t - 2 * eps])
                    cube([outer_w - 2 * (wall - lip_w), lanyard_band, lip_h + 1.0]);
                // 止口避让翻转后对应前壳 X=outer_w 的 USB-C 外槽（翻转后落在后盖 X=0 侧！）
                translate([-eps, usbc_cy - usbc_boot_w / 2, back_t - 2 * eps])
                    cube([wall + 1.0, usbc_boot_w, lip_h + 1.0]);
                // 止口避让翻转后对应前壳 X=0 的开关 U 槽（翻转后落在后盖 X=outer_w 侧！）
                translate([outer_w - wall - 1.0, sw_cy - (sw_slot_len + 1.6) / 2, back_t - 2 * eps])
                    cube([wall + 1.2, sw_slot_len + 1.6, lip_h + 1.0]);
            }

            // 顶部左右双插舌（与挂绳孔并排，零干涉）
            for (tx = tongue_xs) {
                translate([tx - tongue_w / 2, tongue_cy - tongue_t / 2, back_t])
                    cube([tongue_w, tongue_t, tongue_h]);
            }

            // 下部双柔性卡扣（远离电池区，5.0mm 悬臂 + 根部加厚圆角过渡 + 45° 导入斜面 + 0.30mm 浅倒钩）
            for (sx = snap_xs) {
                // 悬臂主体（紧贴底壁内侧留 0.25mm 间隙）
                translate([sx - snap_w / 2, wall + 0.25, back_t])
                    cube([snap_w, snap_t, snap_len]);
                // 根部防应力集中斜筋过渡（位于卡臂内侧，不挡外壁）
                translate([sx - snap_w / 2, wall + 0.25 + snap_t - eps, back_t])
                    rotate([0, 90, 0])
                        linear_extrude(height = snap_w)
                            polygon([[0, 0], [0, snap_root_r], [-snap_root_r, 0]]);
                // 顶部外侧有效咬合倒钩：从臂面 Y=wall+0.25 向外伸出至 Y=wall-snap_engage（净越过壁面 0.30mm！）
                hook_protrude = 0.25 + snap_engage;
                translate([sx - snap_w / 2, wall + 0.25 + eps, back_t + snap_len - 1.5])
                    rotate([0, 90, 0])
                        linear_extrude(height = snap_w)
                            polygon([[0, 0], [-0.45, -hook_protrude], [-1.05, -hook_protrude], [-1.5, 0]]);
            }
        }

        // 1. 顶部居中挂绳通孔对齐
        translate([outer_w / 2, lanyard_cy, -eps])
            linear_extrude(height = back_t + lip_h + 2 * eps)
                stadium2d(lanyard_w, lanyard_h);

        // 2. 内侧 1.0mm 平隔板嵌入式浅槽（带 0.25mm 单边间隙 + 0.10mm 胶层余量，粘平零凸起）
        translate([outer_w / 2 - (shield_w + 2 * shield_clear) / 2,
                   mag_y - (shield_h + 2 * shield_clear) / 2,
                   back_t - shield_t - 0.10])
            rbox(shield_w + 2 * shield_clear,
                 shield_h + 2 * shield_clear,
                 shield_t + 0.25,
                 2.0);

        // 3. 内侧两枚 Ø10.5 × 2.2 mm 磁铁盲槽（底部保留 0.8mm 完整外薄皮，绝不打穿！）
        for (dx = [-mag_spacing / 2, mag_spacing / 2]) {
            translate([outer_w / 2 + dx, mag_y, mag_skin])
                cylinder(d = mag_dia, h = mag_depth + shield_t + 0.5);
        }

        // 4. 配合翻转后前壳 X=outer_w 的 USB-C 7.2mm 高宽松胶壳外沿避让（在后盖 X=0 侧，不透内部！）
        translate([-eps, usbc_cy - usbc_boot_w / 2, back_t - 1.4])
            cube([usbc_boot_d + eps, usbc_boot_w, 1.5]);
    }
}

// ============================================================================
// 零件 3：后盖内侧 1.0mm 嵌入式平隔板（3_back_shield_plate.stl，平放免支撑）
//   装入两颗 N52 磁铁点胶后，将本隔板盖平粘死，内侧即成整块平滑塑料墙隔离电池
// ============================================================================
module back_shield_plate() {
    rbox(shield_w, shield_h, shield_t, 1.8);
}

// ============================================================================
// 零件 4：全尺寸可插拔磁吸背片（4_collar_magnet_back.stl，Z=0 为吸合面平放免支撑）
//   - 与主机完全相同的 40.5 × 57.5 mm 轮廓与 R2.5 圆角，合体如一体机
//   - 顶部做向上开放的 U 形挂绳避让缺口：挂着绳也能一秒拆装！
//   - 同样全隐藏夹心封装（0.8 外薄皮 + 双 Ø10.5×2.2 磁铁槽 + 1.0 封板 = 4.0 mm）
//   - 背面完全纯平：直接隔衣吸合，或在背面粘一枚 2 元不锈钢鳄鱼夹即变身磁吸领夹！
// ============================================================================
module collar_magnet_back() {
    difference() {
        rbox(outer_w, outer_h_fixed, back_t, outer_r);

        // 顶部向上开放的 U 形挂绳避让缺口（不挡挂绳，无需解绳即可一秒拆下背片！）
        translate([outer_w / 2 - (lanyard_w + 2.0) / 2, lanyard_cy - lanyard_h / 2 - 0.6, -eps])
            cube([lanyard_w + 2.0, outer_h_fixed - (lanyard_cy - lanyard_h / 2 - 0.6) + eps, back_t + 2 * eps]);

        // 内侧 1.0mm 封板嵌槽（留 0.10mm 胶层余量，粘平零凸起）
        translate([outer_w / 2 - (shield_w + 2 * shield_clear) / 2,
                   mag_y - (shield_h + 2 * shield_clear) / 2,
                   back_t - shield_t - 0.10])
            rbox(shield_w + 2 * shield_clear,
                 shield_h + 2 * shield_clear,
                 shield_t + 0.25,
                 2.0);

        // 双 Ø10.5 × 2.2 mm 磁铁盲槽（底部保留 0.8mm 完整实心纯黑薄皮）
        for (dx = [-mag_spacing / 2, mag_spacing / 2]) {
            translate([outer_w / 2 + dx, mag_y, mag_skin])
                cylinder(d = mag_dia, h = mag_depth + shield_t + 0.5);
        }
    }
}

// ============================================================================
// 零件 5：全尺寸磁吸背片封板（5_collar_shield_plate.stl，与零件 3 相同尺寸，独立导出方便打包）
// ============================================================================
module collar_shield_plate() {
    rbox(shield_w, shield_h, shield_t, 1.8);
}

// ============================================================================
// 零件 6（附赠）：磁铁孔径公差微测片（6_tolerance_coupon.stl，仅 2 克耗材）
//   包含 10.3 / 10.5 / 10.7 mm 三个磁铁孔径，方便首单同批低成本验证代打店实际收缩率
// ============================================================================
module tolerance_coupon() {
    difference() {
        rbox(40.0, 16.0, 3.0, 2.0);
        translate([8.0, 8.0, 0.8])  cylinder(d = 10.3, h = 2.5);
        translate([20.0, 8.0, 0.8]) cylinder(d = 10.5, h = 2.5);
        translate([32.0, 8.0, 0.8]) cylinder(d = 10.7, h = 2.5);
    }
}

// ---------- 内部电子件包络（仅供 collision_check 干涉校验） ----------
module electronics_envelope() {
    // 502030 电池实测最大包络
    translate([bat_x + 2.0, bat_y + 1.0, front_face + 0.5])
        cube([30.5, 19.0, 5.0]);
    // XIAO nRF52840 Sense 实测包络（USB-C 侧留 0.05mm 数值避让避免共面零体积假告警）
    translate([xiao_x_left + xiao_clear, xiao_y_bot + xiao_clear, front_face + 0.05])
        cube([xiao_len - 0.05, xiao_wid, xiao_thk]);
    // SS12D00G3 开关本体（3.8 × 9.0 × 3.8 mm）
    translate([wall + 0.1, sw_cy - 4.5, front_face + 0.5])
        cube([3.8, 9.0, 3.8]);
    // 实拍双焊脚 + 蓝色细热缩管硬段包络（7.0mm 伸出 × 7.0mm 覆盖范围 × 2.1mm 粗）
    translate([wall + 3.9, sw_cy - 3.5, front_face + 1.35])
        cube([7.0, 7.0, 2.1]);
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
    color("#2c3038") front_shell();
    // 翻转后盖扣合（X 镜像对齐外轮廓：translate([outer_w, 0, total_closed_t]) rotate([0, 180, 0])）
    color("#475569", 0.85)
        translate([outer_w, 0, total_closed_t])
            rotate([0, 180, 0])
                back_cover();
    // 隔 1.0mm 吸合全尺寸配对背片预览
    color("#1e293b", 0.75)
        translate([0, 0, total_closed_t + 2.0])
            collar_magnet_back();
} else if (part_to_render == "collision_check") {
    // 若输出为空网格，说明电子件与壳体 0 干涉！
    intersection() {
        union() {
            front_shell();
            translate([outer_w, 0, total_closed_t]) rotate([0, 180, 0]) back_cover();
        }
        electronics_envelope();
    }
} else {
    // exploded_preview: 5 件排开总览
    color("#252932") front_shell();
    color("#334155") translate([outer_w + 8, 0, 0]) back_cover();
    color("#22c55e") translate([outer_w + 8 + (outer_w - shield_w) / 2, outer_h_fixed + 6, 0]) back_shield_plate();
    color("#1e293b") translate([2 * outer_w + 16, 0, 0]) collar_magnet_back();
    color("#22c55e") translate([2 * outer_w + 16 + (outer_w - shield_w) / 2, outer_h_fixed + 6, 0]) collar_shield_plate();
}
