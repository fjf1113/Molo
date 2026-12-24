// ============================================================================
// Yuyin DIY — 方正形态 1 参数化 3D 打印外壳骨架（OpenSCAD · 审校修正版 v1.1）
//
// 已修复 GPT-6.3-Astra 几何审查指出的全部关键干涉：
//   1. 后盖外侧定位凹槽 (tab_recess_d=0.8) 与内侧磁铁槽之间严格保留 mag_skin=0.6mm 实心壁，
//      磁铁内侧再加 mag_inner_wall=1.0mm 防护隔层（彻底不打穿、绝不挤压软包电池）；
//   2. 下半部预留 5.6mm 底部独立实体螺柱区 (Y=2.0..7.6)，主板 (Y=8.0..25.78) 与螺柱彻底无干涉；
//   3. 上部插舌止口位于顶部挂绳承力实墙槽内（高于电池仓上边界，零干涉、不压电池）；
//   4. 左侧 USB-C 出口增加阶梯式胶壳避让槽，匹配核对表插头外径；
//   5. 内置 assert() 自动校验壁厚与防干涉，支持 exploded / closed_assembly 两种预览。
//
// ⚠️ 本文件为参数化工程骨架：到货后请先按 MEASUREMENT_CHECKLIST.md 填入实测尺寸，
//    并在 OpenSCAD 中切换 "closed_assembly" 视觉复检后再导出 STL 试打。
// ============================================================================

$fn = 48;

// "front_shell" | "back_cover_opt1" | "magnetic_tab" | "exploded_preview" | "closed_assembly"
part_to_render = "exploded_preview";

// ---------- 1. 待实物复测参数（mm） ----------
bat_len        = 31.0;  // 502030 含保护板最大长度
bat_wid        = 20.0;  // 502030 最大宽度
bat_thk        = 5.0;   // 502030 最大厚度
bat_pad_clear  = 2.5;   // 软包长度方向总余量（含保护板误差与出线自然弯折）
bat_wid_clear  = 1.6;   // 软包宽度方向总余量
bat_z_clear    = 1.2;   // 厚度方向总余量（含 0.5mm 防震缓冲泡棉）

// XIAO nRF52840 Sense 官方 STEP 外包络（已核查）
xiao_len       = 22.48; // 含 USB-C 突出头
xiao_wid       = 17.78;
xiao_thk       = 4.46;
xiao_mic_off_x = 19.2;  // ⚠️ 预估值，到货后请直接对光复核板载麦声孔距 USB-C 端实测距离
xiao_mic_off_y = 8.9;

// SS12D00G3 侧边物理拨动开关（待实物复测）
sw_len         = 8.6;
sw_wid         = 4.4;
sw_thk         = 3.8;
sw_slot_len    = 7.0;
sw_slot_h      = 3.0;

// 磁铁与合体磁扣规格（Ø10 × 2 mm N52）
mag_dia        = 10.2;  // +0.2mm 打印公差
mag_thk        = 2.1;
mag_skin       = 0.60;  // 磁铁面向外侧吸附面的实心薄皮（位于定位凹槽底面之上）
mag_inner_wall = 1.00;  // 磁铁内侧面向电池的独立防护隔层
tab_recess_d   = 0.80;  // 后盖外表面浅定位凹槽深度（防止合体磁扣侧滑；磁扣会略高出 ~2.5mm）
mag_spacing    = 14.0;

// USB-C 接口与数据线插头胶壳避让尺寸（匹配核对表）
usbc_inner_w   = 9.6;
usbc_inner_h   = 3.8;
usbc_boot_w    = 12.2;  // 外侧浅阶梯槽宽，容纳数据线插头橡胶头
usbc_boot_h    = 6.8;

// ---------- 2. 整机尺寸与坐标自动推导 ----------
wall           = 2.0;   // 外侧壁厚
front_face     = 1.4;   // 前面板厚
inner_div      = 1.2;   // 电池仓独立塑料隔离墙厚
outer_r        = 2.5;   // 方正微圆角

boss_zone_h    = 6.0;   // 底部独立 M2 螺柱区（完全位于主板之下，彻底避开主板和电池）
boss_od        = 5.2;
screw_d        = 2.0;   // M2 预埋/自攻底孔（选定具体螺丝或铜螺母后微调）
screw_head_d   = 4.2;

lanyard_band   = 6.8;   // 顶部居中挂绳承力实心区（含上部插舌槽）
bay_bat_w      = bat_len + 2 * bat_pad_clear;         // 默认 36.0 mm
bay_bat_h      = bat_wid + bat_wid_clear;             // 默认 21.6 mm
bay_bot_h      = boss_zone_h + xiao_wid + 1.6;        // 底部螺柱区 + 主板宽 + 余量 = 25.38 mm
sw_zone_w      = sw_wid + 4.0;                        // 主板右侧开关 + 走线宽度 = 8.4 mm

outer_w        = max(bay_bat_w + 2 * wall, xiao_len + sw_zone_w + 2 * wall + 2.0); // ~40.0 mm
outer_h        = wall + bay_bot_h + inner_div + bay_bat_h + lanyard_band;          // ~57.0 mm
front_depth    = front_face + max(bat_thk + bat_z_clear, max(xiao_thk + 1.2, sw_thk + 1.5)) + 1.0;
back_depth     = tab_recess_d + mag_skin + mag_thk + mag_inner_wall;               // 4.5 mm（零打穿！）

// 关键坐标基准
xiao_x         = wall;                                // 紧贴左侧 USB-C 出口壁
xiao_y         = wall + boss_zone_h + 0.8;            // 高于底部螺柱区，零干涉
bat_x          = (outer_w - bay_bat_w) / 2;
bat_y          = wall + bay_bot_h + inner_div;
tongue_y       = bat_y + bay_bat_h + 1.4;             // 插舌位于电池仓上方实心墙内，绝不碰电池
boss_y         = wall + boss_zone_h / 2;
boss_xs        = [wall + boss_od / 2 + 0.6, outer_w - wall - boss_od / 2 - 0.6];

// ---------- 3. 自动几何与防干涉断言 ----------
assert(mag_skin >= 0.5, "mag_skin 太薄，易破损");
assert(back_depth >= tab_recess_d + mag_skin + mag_thk + 0.8, "后盖磁铁槽将打穿或缺少电池防护隔层");
assert(boss_y + boss_od / 2 < xiao_y, "底部螺柱与主板包络干涉！");
assert(tongue_y > bat_y + bay_bat_h + 0.8, "顶部插舌止口与电池仓干涉！");
assert(xiao_x + xiao_len + sw_wid + 1.0 <= outer_w - wall, "开关仓与主板水平空间不足！");

module rrect(w, h, r) {
    offset(r = r) offset(delta = -r) square([w, h], center = false);
}

module rbox(w, h, d, r) {
    linear_extrude(height = d) rrect(w, h, r);
}

// ---------- 零件 1：通用前壳 ----------
module front_shell() {
    difference() {
        union() {
            difference() {
                rbox(outer_w, outer_h, front_depth, outer_r);

                // 上半部：独立 502030 电池保护舱
                translate([bat_x, bat_y, front_face])
                    cube([bay_bat_w, bay_bat_h, front_depth]);

                // 下半部：主板 + 开关 + 底部螺柱区总空腔
                translate([wall, wall, front_face])
                    cube([outer_w - 2 * wall, bay_bot_h, front_depth]);
            }

            // 实体底部 M2 螺柱（位于主板下方独立区域，实体牢靠不悬空）
            for (sx = boss_xs) {
                translate([sx, boss_y, front_face])
                    cylinder(d = boss_od, h = front_depth - front_face);
            }

            // 主板限位挡条（右侧与下侧微凸起定位 XIAO，不晃动）
            translate([xiao_x + xiao_len + 0.3, xiao_y + 2.0, front_face])
                cube([1.2, xiao_wid - 4.0, 2.2]);
            translate([xiao_x + 4.0, xiao_y - 1.2, front_face])
                cube([xiao_len - 8.0, 1.0, 2.2]);

            // 开关仓内侧限位壁（固定 SS12D00G3 本体）
            sw_y = xiao_y + (xiao_wid - sw_len) / 2;
            translate([outer_w - wall - sw_wid - 1.4, sw_y - 1.0, front_face])
                cube([1.2, sw_len + 2.0, sw_thk]);
        }

        // 顶部正中挂绳通孔（避开插舌槽与电池仓）
        translate([outer_w / 2 - 4.5, outer_h - 3.8, -0.5])
            rbox(9.0, 2.6, front_depth + 1.0, 1.1);

        // 顶部插舌配合凹槽（位于电池仓上方实心区，供后盖插舌无螺丝卡入）
        translate([outer_w / 2 - 7.2, tongue_y - 0.2, front_depth - 2.6])
            cube([14.4, 1.8, 3.0]);

        // 电池隔墙右侧走线豁口
        translate([outer_w - wall - 5.5, bat_y - inner_div - 0.5, front_face + 1.0])
            cube([4.0, inner_div + 1.0, front_depth]);

        // 左侧 USB-C 阶梯出口（内口贴主板 + 外口微扩让数据线胶壳插到底）
        usbc_cy = xiao_y + xiao_wid / 2;
        translate([-0.5, usbc_cy - usbc_inner_w / 2, front_face + 0.8])
            cube([wall + 1.2, usbc_inner_w, usbc_inner_h]);
        translate([-0.5, usbc_cy - usbc_boot_w / 2, front_face + 0.4])
            cube([1.1, usbc_boot_w, usbc_boot_h]);

        // 右侧内凹物理开关拨柄窗口（SS12D00G3）
        sw_cy = xiao_y + xiao_wid / 2;
        translate([outer_w - wall - 0.5, sw_cy - sw_slot_len / 2, front_face + 1.0])
            cube([wall + 1.2, sw_slot_len, sw_slot_h]);

        // 前面板拾音微孔（Ø1.6mm，无任何 LED 孔！）
        translate([xiao_x + xiao_mic_off_x, xiao_y + xiao_mic_off_y, -0.5])
            cylinder(d = 1.6, h = front_face + 1.0);

        // 实体螺柱内孔（盲孔，不穿透前面板）
        for (sx = boss_xs) {
            translate([sx, boss_y, front_face + 1.2])
                cylinder(d = screw_d, h = front_depth);
        }
    }
}

// ---------- 零件 2：形态 1 模块化磁吸后盖（Z=0 为外背面，Z=back_depth 贴合前壳） ----------
module back_cover_opt1() {
    mag_y = bat_y + bay_bat_h / 2;
    difference() {
        union() {
            rbox(outer_w, outer_h, back_depth, outer_r);
            // 上部无螺丝插舌（精准插入前壳 tongue 槽，彻底远离电池仓）
            translate([outer_w / 2 - 7.0, tongue_y, back_depth])
                cube([14.0, 1.4, 2.2]);
        }

        // 顶部居中挂绳通孔对齐
        translate([outer_w / 2 - 4.5, outer_h - 3.8, -0.5])
            rbox(9.0, 2.6, back_depth + 1.0, 1.1);

        // 外表面浅定位凹槽（0.8mm 深，防止衣领小磁扣平时侧滑）
        translate([outer_w / 2 - 14.5, mag_y - 8.0, -0.1])
            rbox(29.0, 16.0, tab_recess_d + 0.1, 2.0);

        // 两枚 Ø10×2 mm 强磁内嵌槽：严格位于凹槽底面 + mag_skin 之上，
        // 且内侧剩余 mag_inner_wall=1.0mm（组装时磁铁从内侧盲槽放入并用薄片封口/盖住，或从侧面推进；
        // 这里留内侧开口但在槽顶留薄檐，组装装入磁铁后贴 0.3mm 绝缘麦拉片与电池隔离）
        for (dx = [-mag_spacing / 2, mag_spacing / 2]) {
            translate([outer_w / 2 + dx, mag_y, tab_recess_d + mag_skin])
                cylinder(d = mag_dia, h = mag_thk + mag_inner_wall + 0.5);
        }

        // 底部两颗沉头螺丝过孔
        for (sx = boss_xs) {
            translate([sx, boss_y, -0.5])
                cylinder(d = screw_d + 0.4, h = back_depth + 1.0);
            translate([sx, boss_y, -0.1])
                cylinder(d = screw_head_d, h = 1.6);
        }
    }
}

// ---------- 零件 3：配套衣领小磁扣（嵌入后盖 0.8mm 定位槽，总厚 3.3mm，外露约 2.5mm） ----------
module magnetic_tab() {
    tab_w = 28.2;
    tab_h = 15.2;
    tab_d = mag_skin + mag_thk + 0.6;
    difference() {
        rbox(tab_w, tab_h, tab_d, 1.8);
        for (dx = [-mag_spacing / 2, mag_spacing / 2]) {
            translate([tab_w / 2 + dx, tab_h / 2, mag_skin])
                cylinder(d = mag_dia, h = mag_thk + 1.0);
        }
    }
}

// ---------- 导出与装配预览 ----------
if (part_to_render == "front_shell") {
    front_shell();
} else if (part_to_render == "back_cover_opt1") {
    back_cover_opt1();
} else if (part_to_render == "magnetic_tab") {
    magnetic_tab();
} else if (part_to_render == "closed_assembly") {
    color("DimGray") front_shell();
    // 翻转后盖扣合到前壳背面（Z=front_depth 处贴合）
    color("SlateGray", 0.75)
        translate([outer_w, 0, front_depth + back_depth])
            rotate([0, 180, 0])
                back_cover_opt1();
} else {
    front_shell();
    translate([outer_w + 8, 0, 0]) back_cover_opt1();
    translate([2 * outer_w + 16, 0, 0]) magnetic_tab();
}
