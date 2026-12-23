// SPDX-License-Identifier: Apache-2.0
// Render one animated story film from a JSON script, with macOS built-ins only.
//
//   swiftc -O scripts/film/render_film.swift -o /tmp/render_film
//   /tmp/render_film film.json out.mp4 [--stills DIR]
//
// Characters are drawn, never photographed or generated from a real person. Every
// frame carries the script's "badge" (animated story, fictional characters), and a
// substance is only ever an abstract dark shape ("wisp"): no product, no method.
import AVFoundation
import AppKit

let W = 1280.0, H = 720.0, FPS = 15.0, RATE = 22050.0

// ------------------------------------------------------------- script
struct Film: Decodable {
    var title: String; var title_en: String; var badge: String; var intro: String; var intro_en: String
    var font: String?; var voices: [String: String]; var rate: Int?
    var pitch: [String: Double]?  // per speaker, 1 = the voice as installed; tells speakers apart when a language has one voice
    var pace: [String: Double]?   // per speaker, 1 = the film's rate; below 1 is slower
    var cast: [String: Cast]; var scenes: [Scene]; var outro: String; var outro_en: String
}
struct Cast: Decodable {
    var skin: String; var hair: String; var style: String; var top: String; var legs: String
    var size: Double?; var dress: Bool?; var glasses: Bool?
    var name: String?; var name_en: String?  // shown when they speak; required for anyone with a line
}
struct Scene: Decodable {
    var bg: Backdrop; var props: [Prop]?; var actors: [Actor]?; var lines: [Line]
    var mood: String?; var zoom: [Double]?; var shade: [Double]?
}
struct Backdrop: Decodable { var kind: String; var sky: [String]?; var ground: String?; var far: String?; var sun: [Double]?; var night: Bool? }
struct Prop: Decodable { var type: String; var x: Double; var y: Double?; var s: Double?; var color: String?; var text: String?; var front: Bool? }
struct Actor: Decodable {
    var who: String; var x: [Double]; var y: Double?; var pose: String; var face: String?; var left: Bool?
    var grip: [Double]?; var fade: [Double]?
}
struct Line: Decodable { var v: String?; var t: String; var en: String? }

func fail(_ m: String) -> Never { FileHandle.standardError.write((m + "\n").data(using: .utf8)!); exit(1) }
let args = CommandLine.arguments
if args.count < 3 { fail("usage: render_film film.json out.mp4 [--stills DIR]") }
let film: Film
do { film = try JSONDecoder().decode(Film.self, from: Data(contentsOf: URL(fileURLWithPath: args[1]))) }
catch { fail("\(args[1]): \(error)") }
let stills = args.firstIndex(of: "--stills").map { args[$0 + 1] }

// ------------------------------------------------------------- drawing helpers
func col(_ hex: String, _ a: Double = 1) -> CGColor {
    let v = UInt32(hex.replacingOccurrences(of: "#", with: ""), radix: 16) ?? 0
    return CGColor(red: Double(v >> 16 & 255) / 255, green: Double(v >> 8 & 255) / 255, blue: Double(v & 255) / 255, alpha: a)
}
func lerp(_ a: Double, _ b: Double, _ t: Double) -> Double { a + (b - a) * t }
func ease(_ t: Double) -> Double { let x = min(max(t, 0), 1); return x * x * (3 - 2 * x) }
func ramp(_ r: [Double]?, _ t: Double, _ d: Double = 0) -> Double {
    guard let r = r, let f = r.first else { return d }
    return r.count > 1 ? lerp(f, r[1], ease(t)) : f
}
struct P {
    let c: CGContext
    func rect(_ x: Double, _ y: Double, _ w: Double, _ h: Double, _ k: CGColor, _ r: Double = 0) {
        c.setFillColor(k)
        c.addPath(CGPath(roundedRect: CGRect(x: x, y: y, width: w, height: h), cornerWidth: min(r, w / 2), cornerHeight: min(r, h / 2), transform: nil))
        c.fillPath()
    }
    func oval(_ x: Double, _ y: Double, _ rx: Double, _ ry: Double, _ k: CGColor) {
        c.setFillColor(k); c.fillEllipse(in: CGRect(x: x - rx, y: y - ry, width: 2 * rx, height: 2 * ry))
    }
    func poly(_ p: [(Double, Double)], _ k: CGColor) {
        c.setFillColor(k); c.move(to: CGPoint(x: p[0].0, y: p[0].1))
        for q in p.dropFirst() { c.addLine(to: CGPoint(x: q.0, y: q.1)) }
        c.closePath(); c.fillPath()
    }
    func line(_ p: [(Double, Double)], _ w: Double, _ k: CGColor) {
        c.setStrokeColor(k); c.setLineWidth(w); c.setLineCap(.round); c.setLineJoin(.round)
        c.move(to: CGPoint(x: p[0].0, y: p[0].1))
        for q in p.dropFirst() { c.addLine(to: CGPoint(x: q.0, y: q.1)) }
        c.strokePath()
    }
    func curve(_ a: (Double, Double), _ m: (Double, Double), _ b: (Double, Double), _ w: Double, _ k: CGColor) {
        c.setStrokeColor(k); c.setLineWidth(w); c.setLineCap(.round)
        c.move(to: CGPoint(x: a.0, y: a.1)); c.addQuadCurve(to: CGPoint(x: b.0, y: b.1), control: CGPoint(x: m.0, y: m.1)); c.strokePath()
    }
    func grad(_ a: String, _ b: String) {
        let g = CGGradient(colorsSpace: CGColorSpaceCreateDeviceRGB(), colors: [col(a), col(b)] as CFArray, locations: [0, 1])!
        c.drawLinearGradient(g, start: CGPoint(x: 0, y: H), end: CGPoint(x: 0, y: 150), options: [.drawsAfterEndLocation])
    }
    func text(_ s: String, _ box: CGRect, _ size: Double, _ k: CGColor, bold: Bool = false, center: Bool = true) {
        let a = attr(s, size, k, bold, center)
        let f = CTFramesetterCreateWithAttributedString(a)
        let need = CTFramesetterSuggestFrameSizeWithConstraints(f, CFRange(), nil, CGSize(width: box.width, height: 4000), nil)
        if need.height > box.height + 1 { overflow.insert(s) }
        let y = box.minY + max(0, (box.height - need.height) / 2)
        CTFrameDraw(CTFramesetterCreateFrame(f, CFRange(), CGPath(rect: CGRect(x: box.minX, y: y, width: box.width, height: need.height + 2), transform: nil), nil), c)
    }
}
var overflow = Set<String>()  // captions that did not fit; reported, and the render fails
func attr(_ s: String, _ size: Double, _ k: CGColor, _ bold: Bool, _ center: Bool) -> NSAttributedString {
    var font = film.font.flatMap { NSFont(name: $0, size: size) } ?? NSFont.systemFont(ofSize: size, weight: bold ? .bold : .medium)
    if bold, film.font != nil { font = NSFontManager.shared.convert(font, toHaveTrait: .boldFontMask) }
    let st = NSMutableParagraphStyle(); st.alignment = center ? .center : .left; st.lineBreakMode = .byWordWrapping
    return NSAttributedString(string: s, attributes: [.font: font, .foregroundColor: NSColor(cgColor: k)!, .paragraphStyle: st])
}

let GROUND = 250.0  // feet level; captions sit below

// ------------------------------------------------------------- backdrops and props
func backdrop(_ p: P, _ b: Backdrop, _ t: Double) {
    let sky = b.sky ?? ["#7db7d8", "#f6e2c0"]
    let g = b.ground ?? "#9a8a66", far = b.far ?? "#6f8f7a"
    if b.kind == "room" {
        p.rect(0, 0, W, H, col(sky[0])); p.rect(0, 0, W, GROUND + 30, col(g))
        p.rect(0, GROUND + 28, W, 10, col("#000000", 0.18))
        p.rect(900, 420, 210, 190, col("#fffaf0"), 6)
        p.rect(912, 432, 186, 166, col(b.night == true ? "#1d2746" : sky[1]), 4)
        if b.night == true { p.oval(1050, 555, 18, 18, col("#f5edc9")) }
        p.rect(1001, 432, 8, 166, col("#fffaf0")); p.rect(912, 511, 186, 8, col("#fffaf0"))
        return
    }
    p.grad(sky[0], sky[1])
    if b.night == true {
        for i in 0..<60 { let x = Double((i * 397) % 1280), y = 420 + Double((i * 211) % 290)
            p.oval(x, y, 1.6, 1.6, col("#ffffff", 0.35 + 0.35 * sin(t * 2 + Double(i)))) }
    }
    if let s = b.sun, s.count > 1 {
        p.oval(s[0], s[1], 95, 95, col(b.night == true ? "#ffffff" : "#ffe9a8", 0.16))
        p.oval(s[0], s[1], 48, 48, col(b.night == true ? "#f3efd9" : "#ffdf8a"))
    }
    for i in 0..<3 where b.night != true {
        let x = (Double(i) * 470 + 120 + t * 9).truncatingRemainder(dividingBy: 1500) - 110, y = 590 + Double(i % 2) * 55
        for (dx, dy, r) in [(0.0, 0.0, 30.0), (34, 12, 38), (74, 2, 28)] { p.oval(x + dx, y + dy, r * 1.35, r * 0.75, col("#ffffff", 0.55)) }
    }
    switch b.kind {
    case "sea":
        p.rect(0, 0, W, 380, col(far))
        for i in 0..<16 { let y = 268 + Double(i % 6) * 19, x = Double((i * 263) % 1280) + 14 * sin(t * 1.1 + Double(i))
            p.rect(x, y, 70, 3, col("#ffffff", 0.35), 2) }
    case "hills":
        for (k, a) in [(0.0, 0.55), (1.0, 1.0)] {
            let q = CGMutablePath(); q.move(to: CGPoint(x: 0, y: 0))
            for x in stride(from: 0.0, through: W, by: 20) { q.addLine(to: CGPoint(x: x, y: 400 - k * 70 + 62 * sin(x / 170 + k * 2) + 26 * sin(x / 71 + k))) }
            q.addLine(to: CGPoint(x: W, y: 0)); q.closeSubpath(); p.c.setFillColor(col(far, a)); p.c.addPath(q); p.c.fillPath()
        }
    case "flatmountain":
        p.poly([(120, 250), (300, 430), (390, 530), (890, 530), (960, 455), (1050, 420), (1240, 250)], col(far))
        p.poly([(390, 530), (420, 480), (470, 520), (560, 470), (640, 520), (760, 475), (890, 530)], col("#ffffff", 0.18))
    case "towers":
        for i in 0..<15 { let x = Double(i) * 90 - 20, h = 170 + Double((i * 73) % 5) * 42
            p.rect(x, 230, 74, h, col(far, i % 2 == 0 ? 1 : 0.8))
            for r in 0..<Int(h / 34) { for q in 0..<3 where (i * 7 + r * 3 + q * 5) % 4 != 0 {
                p.rect(x + 11 + Double(q) * 20, 246 + Double(r) * 34, 11, 15, col(b.night == true ? "#ffdf94" : "#ffffff", b.night == true ? 0.8 : 0.3)) } } }
    default:  // "houses"
        for i in 0..<10 { let x = Double(i) * 136 - 30, h = 105 + Double((i * 53) % 4) * 26
            p.rect(x, 230, 122, h, col(i % 3 == 0 ? far : (i % 3 == 1 ? "#d9b48a" : "#c98f78")))
            p.rect(x - 4, 230 + h, 130, 9, col("#000000", 0.22))
            p.rect(x + 20, 292, 24, 34, col(b.night == true ? "#ffdf94" : "#4a5560", 0.75)); p.rect(x + 74, 230, 28, 62, col("#5c4634")) }
    }
    p.rect(0, 0, W, GROUND + 14, col(g))
    p.rect(0, GROUND + 10, W, 5, col("#000000", 0.10))
}

func prop(_ p: P, _ o: Prop, _ t: Double) {
    let c = p.c; c.saveGState(); defer { c.restoreGState() }
    c.translateBy(x: o.x, y: o.y ?? GROUND); c.scaleBy(x: o.s ?? 1, y: o.s ?? 1)
    let k = o.color
    switch o.type {
    case "ball":
        let b = abs(sin(t * 3)) * 46; p.oval(0, 2, 20 - b / 8, 4, col("#000000", 0.2))
        p.oval(0, 18 + b, 18, 18, col(k ?? "#ffffff")); p.oval(0, 18 + b, 6, 6, col("#333333", 0.8))
    case "stillball": p.oval(0, 18, 18, 18, col(k ?? "#ffffff")); p.oval(0, 18, 6, 6, col("#333333", 0.8))
    case "goal":
        p.line([(0, 0), (0, 160), (230, 160), (230, 0)], 9, col("#f4f4f4"))
        for i in 1..<9 { p.line([(Double(i) * 26, 0), (Double(i) * 26, 158)], 1.2, col("#ffffff", 0.5)) }
        for i in 1..<6 { p.line([(0, Double(i) * 27), (230, Double(i) * 27)], 1.2, col("#ffffff", 0.5)) }
    case "uprights":  // American football goalposts
        p.line([(0, 0), (0, 80)], 10, col("#f0c23b")); p.line([(-70, 230), (-70, 80), (70, 80), (70, 230)], 8, col("#f0c23b"))
    case "football": c.rotate(by: 0.4); p.oval(0, 14, 22, 13, col("#8a4b2a")); p.line([(-8, 14), (8, 14)], 2.5, col("#ffffff"))
    case "lights":
        p.rect(-5, 0, 10, 330, col("#5d6670")); p.rect(-48, 322, 96, 46, col("#5d6670"), 4)
        for i in 0..<6 { p.oval(-32 + Double(i % 3) * 32, 334 + Double(i / 3) * 22, 11, 9, col("#fff6cf")) }
        p.poly([(-48, 326), (48, 326), (260, -10), (-260, -10)], col("#fff6cf", 0.10))
    case "lamp":
        p.rect(-4, 0, 8, 235, col("#4c545c")); p.line([(0, 232), (42, 242)], 7, col("#4c545c")); p.oval(48, 238, 15, 9, col("#fff0b8"))
        p.poly([(38, 234), (58, 234), (130, 0), (-34, 0)], col("#fff0b8", 0.13))
    case "busstop":
        p.rect(-90, 0, 8, 180, col("#5b6b78")); p.rect(100, 0, 8, 180, col("#5b6b78")); p.rect(-108, 178, 236, 14, col(k ?? "#2f7f9e"), 4)
        p.rect(-82, 40, 182, 130, col("#d9eef5", 0.35)); p.rect(-60, 42, 130, 10, col("#5b6b78"), 3)
    case "truck", "car":
        let low = o.type == "car", body = col(k ?? (low ? "#7a3fa0" : "#b5473c")), y = low ? 14.0 : 34.0
        if low {
            p.poly([(-150, y), (-150, y + 38), (-86, y + 48), (-46, y + 84), (52, y + 84), (92, y + 48), (152, y + 40), (152, y)], body)
            p.poly([(-72, y + 48), (-40, y + 76), (0, y + 76), (0, y + 48)], col("#cfe6ee")); p.poly([(8, y + 48), (8, y + 76), (46, y + 76), (76, y + 48)], col("#cfe6ee"))
        } else {
            p.rect(-160, y, 320, 48, body, 8); p.poly([(-20, y + 46), (-4, y + 100), (74, y + 100), (104, y + 46)], body)
            p.poly([(-2, y + 50), (8, y + 90), (68, y + 90), (88, y + 50)], col("#cfe6ee"))
        }
        for x in [-98.0, 98.0] { p.oval(x, low ? 22 : 30, low ? 24 : 32, low ? 24 : 32, col("#23262b")); p.oval(x, low ? 22 : 30, 12, 12, col("#b9bec4")) }
        p.oval(150, y + 26, 7, 8, col("#fff0b8"))
    case "motorbike":
        for x in [-58.0, 58.0] { p.oval(x, 26, 27, 27, col("#23262b")); p.oval(x, 26, 15, 15, col("#aab0b6")) }
        p.line([(-58, 26), (-14, 60), (34, 58), (58, 26)], 9, col(k ?? "#c0392b")); p.rect(-44, 58, 60, 12, col("#23262b"), 6)
        p.line([(34, 58), (30, 92), (14, 98)], 6, col("#444a50"))
    case "fallenbike":
        for x in [-50.0, 50.0] { p.oval(x, 14, 28, 13, col("#23262b")); p.oval(x, 14, 15, 6, col("#aab0b6")) }
        p.line([(-50, 18), (0, 30), (50, 18)], 9, col(k ?? "#c0392b"))
    case "seawall": p.rect(-700, 0, 1400, 74, col(k ?? "#d8cdb8")); p.rect(-700, 70, 1400, 12, col("#efe7d6")); for i in 0..<14 { p.rect(-690 + Double(i) * 104, 0, 3, 70, col("#000000", 0.08)) }
    case "speaker": p.rect(-24, 0, 48, 70, col("#2b2f36"), 6); let r = 14 + 2 * sin(t * 12); p.oval(0, 24, r, r, col("#8a93a0")); p.oval(0, 52, 8, 8, col("#8a93a0"))
    case "gas":
        for x in [-150.0, 140] { p.rect(x, 0, 12, 200, col("#e9ecef")) }
        p.rect(-210, 196, 420, 40, col(k ?? "#c8483d"), 4); p.rect(-210, 196, 420, 8, col("#ffffff", 0.7))
        p.poly([(-190, 196), (190, 196), (250, 0), (-250, 0)], col("#fff6cf", 0.12))
        for x in [-60.0, 40] { p.rect(x, 0, 36, 84, col("#f4f4f4"), 5); p.rect(x + 6, 50, 24, 22, col("#3b4a58"), 2) }
    case "bunting":
        p.curve((-560, 0), (0, -70), (560, 0), 3, col("#ffffff", 0.7))
        for i in 0..<15 { let f = Double(i) / 14, x = -560 + 1120 * f, y = -140 * f * (1 - f) + 2 * sin(t * 2 + Double(i))
            p.poly([(x - 14, y), (x + 14, y), (x, y - 30)], col(["#e2574c", "#f0b429", "#3f9e8f", "#7a5fc0"][i % 4])) }
    case "bench": p.rect(-110, 38, 220, 12, col("#8a6242"), 3); p.rect(-92, 0, 10, 40, col("#5e4430")); p.rect(82, 0, 10, 40, col("#5e4430"))
    case "chair": p.rect(-34, 46, 68, 10, col(k ?? "#8a6242"), 3); p.rect(-34, 0, 7, 48, col("#5e4430")); p.rect(27, 0, 7, 48, col("#5e4430")); p.rect(-34, 50, 7, 78, col("#5e4430")); p.rect(-34, 104, 60, 9, col(k ?? "#8a6242")); p.rect(-34, 82, 60, 9, col(k ?? "#8a6242"))
    case "desk":
        p.rect(-120, 78, 240, 13, col("#a97a50"), 3); p.rect(-108, 0, 10, 80, col("#7c5636")); p.rect(98, 0, 10, 80, col("#7c5636"))
        for i in 0..<4 { p.rect(30 + Double(i % 2) * 4, 91 + Double(i) * 11, 62, 10, col(["#c0564a", "#3f7cac", "#e0b04c", "#5b9a72"][i]), 2) }
        p.rect(-70, 91, 70, 5, col("#ffffff"))
    case "table":
        p.rect(-170, 74, 340, 14, col(k ?? "#a97a50"), 4); p.rect(-150, 0, 12, 76, col("#7c5636")); p.rect(138, 0, 12, 76, col("#7c5636"))
        for x in [-100.0, -20, 70] { p.oval(x, 93, 30, 8, col("#f7f3ea")); p.oval(x, 97, 18, 6, col("#d98f4a")) }
    case "frame":  // a photograph of someone who has died, with a small light
        p.rect(-50, 60, 100, 124, col("#7c5636"), 4); p.rect(-41, 69, 82, 106, col("#f3ead6"))
        p.oval(0, 132, 19, 22, col(k ?? "#8d5a3b")); p.oval(0, 146, 20, 13, col("#22201f")); p.rect(-30, 69, 60, 34, col("#4d7ea8"), 14)
        p.rect(-80, 46, 160, 12, col("#8a6242"), 3); p.rect(64, 58, 9, 24, col("#fff7e0")); p.oval(68.5, 90 + sin(t * 9), 5, 9, col("#ffb648"))
    case "door":
        p.rect(-62, 0, 124, 236, col("#6d4c36"), 4); p.rect(-52, 6, 104, 222, col(k ?? "#94694a"), 3); p.oval(36, 112, 6, 6, col("#e3c16f"))
    case "gate":
        p.rect(-130, 0, 14, 190, col("#6d747b")); p.rect(116, 0, 14, 190, col("#6d747b"))
        for i in 0..<9 { p.rect(-104 + Double(i) * 25, 8, 7, 164, col(k ?? "#8d959c")) }
        p.rect(-116, 40, 232, 8, col("#8d959c")); p.rect(-116, 146, 232, 8, col("#8d959c")); p.rect(-15, 78, 30, 28, col("#d9a441"), 5)
    case "clinic":
        p.rect(-190, 0, 380, 220, col(k ?? "#e8f1ee"), 4); p.rect(-200, 216, 400, 14, col("#5aa18c"), 4)
        p.rect(-36, 0, 72, 112, col("#7fb8c9"), 3); p.rect(-2, 0, 4, 112, col("#ffffff"))
        for x in [-140.0, 84] { p.rect(x, 96, 58, 52, col("#a9d4df"), 3) }
        p.rect(-7, 152, 14, 44, col("#2f9e77")); p.rect(-22, 167, 44, 14, col("#2f9e77"))
        if let s = o.text { p.text(s, CGRect(x: -185, y: 232, width: 370, height: 40), 24, col("#24433b"), bold: true) }
    case "board":
        p.rect(-250, 78, 500, 250, col("#7c5636"), 6); p.rect(-240, 88, 480, 230, col("#2f5b4c"), 3)
        if let s = o.text { p.text(s, CGRect(x: -225, y: 96, width: 450, height: 214), 28, col("#f4f7ef"), bold: true) }
    case "tree": p.rect(-10, 0, 20, 110, col("#6b4b32")); for (x, y, r) in [(-34.0, 128.0, 44.0), (30, 134, 48), (0, 172, 50)] { p.oval(x, y, r, r, col(k ?? "#4f8a5b")) }
    case "palm":
        p.curve((0, 0), (18, 110), (6, 226), 13, col("#8a6a48"))
        for i in 0..<7 { let a = Double(i) * 0.52 + 0.02 + 0.04 * sin(t * 1.4 + Double(i)); p.curve((6, 226), (6 + cos(a) * 62, 262 + sin(a) * 22), (6 + cos(a) * 108, 214 + sin(a) * 36), 11, col(k ?? "#3f8a58")) }
    case "phone": p.rect(-13, 0, 26, 46, col("#23262b"), 5); p.rect(-10, 5, 20, 35, col("#9fd3e6"), 2)
    case "watch": p.rect(-5, 0, 10, 52, col("#6d4c36"), 3); p.oval(0, 26, 14, 14, col("#d9b354")); p.oval(0, 26, 10, 10, col("#ffffff"))
    case "wisp":  // the substance: abstract on purpose
        for i in 0..<5 { let a = t * 1.6 + Double(i) * 1.25; p.oval(8 * cos(a), 10 * sin(a * 0.8) + Double(i) * 3, 11 - Double(i), 11 - Double(i), col("#1b1626", 0.62)) }
    case "sofa": p.rect(-150, 26, 300, 46, col(k ?? "#6b8fa3"), 14); p.rect(-150, 60, 300, 66, col(k ?? "#6b8fa3"), 18); p.rect(-168, 20, 36, 76, col("#557587"), 14); p.rect(132, 20, 36, 76, col("#557587"), 14)
    default: fail("unknown prop '\(o.type)'")
    }
}

// ------------------------------------------------------------- characters
func person(_ p: P, _ a: Actor, _ t: Double, _ u: Double, mouth: Double?) {
    guard let k = film.cast[a.who] else { fail("no cast member '\(a.who)'") }
    let c = p.c, x = ramp(a.x, u), moving = a.x.count > 1 && abs(a.x[1] - a.x[0]) > 4 && u < 0.98
    var pose = a.pose
    if (pose == "walk" || pose == "run") && !moving { pose = "stand" }
    let s = (k.size ?? 1) * 1.12, face = a.face ?? "neutral"
    c.saveGState(); defer { c.restoreGState() }
    c.setAlpha(ramp(a.fade, u, 1)); c.beginTransparencyLayer(auxiliaryInfo: nil); defer { c.endTransparencyLayer() }
    c.translateBy(x: x, y: a.y ?? GROUND); c.scaleBy(x: a.left == true ? -s : s, y: s)
    let skin = col(k.skin), top = col(k.top), legs = col(k.legs), shoe = col("#2a2d33")
    let sp = pose == "run" ? 11.0 : 6.5, w = sin(t * sp), breathe = 1.6 * sin(t * 1.9 + x)
    let sitting = ["sit", "slump", "sitTalk"].contains(pose)
    let hip = sitting ? 50.0 : 88.0 + ((pose == "walk" || pose == "run") ? 3 * abs(w) : 0)
    let sh = hip + 72 + breathe, lean = pose == "run" ? 12.0 : (pose == "slump" ? 16.0 : (pose == "limp" ? 7 : 0))
    p.oval(0, 0, 46, 6, col("#000000", 0.16))
    // legs
    func leg(_ hx: Double, _ kx: Double, _ ky: Double, _ fx: Double, _ fy: Double) {
        p.line([(hx, hip), (kx, ky), (fx, fy + 7)], 19, k.dress == true ? skin : legs); p.rect(fx - 9, fy, 30, 11, shoe, 5)
    }
    if sitting { leg(-6, 34, 48, 34, 0); leg(8, 46, 50, 48, 0) }
    else if pose == "walk" || pose == "run" {
        let q = pose == "run" ? 34.0 : 21.0
        leg(-7, -7 + w * q * 0.6, 46, -7 + w * q, max(0, -w) * 13); leg(7, 7 - w * q * 0.6, 46, 7 - w * q, max(0, w) * 13)
    } else if pose == "kick" { let q = max(0, sin(t * 3)); leg(-8, -10, 45, -12, 0); leg(8, 22 + q * 14, 52, 26 + q * 40, q * 34) }
    else if pose == "limp" { leg(-9, -9, 44, -11, 0); leg(9, 20, 48, 24, 5) }
    else { leg(-11, -12, 44, -13, 0); leg(11, 12, 44, 13, 0) }
    // back arm, body, front arm
    func arm(_ sx: Double, _ ex: Double, _ ey: Double, _ hx: Double, _ hy: Double) {
        p.line([(sx, sh - 9), (ex, ey), (hx, hy)], 14, skin); p.line([(sx, sh - 9), (lerp(sx, ex, 0.8), lerp(sh - 9, ey, 0.8))], 18, top)
        p.oval(hx, hy, 8.5, 8.5, skin)
    }
    let L = lean, e = sh - 40, g = 3 * sin(t * 4.2)
    switch pose {
    case "walk", "run": let q = pose == "run" ? 30.0 : 18; arm(-20 + L, -24 + L - w * q, e, -20 + L - w * q * 1.6, e - 28 + (pose == "run" ? 26 : 0))
    case "refuse": arm(-20, -40, e, -30, e - 26)
    case "cheer": arm(-20, -42, sh + 18, -34 + g, sh + 58)
    default: arm(-21 + L * 0.7, -30 + L, e, -26 + L, e - 32)
    }
    p.rect(-9 + L, sh - 6, 18, 24, skin, 6)
    c.saveGState(); c.translateBy(x: 0, y: hip); c.concatenate(CGAffineTransform(a: 1, b: 0, c: L / 72, d: 1, tx: 0, ty: 0))
    if k.dress == true && !sitting { p.poly([(-24, 70), (24, 70), (38, -52), (-38, -52)], top) }
    p.rect(-27, -12, 54, 86 + breathe, top, 17); c.restoreGState()
    switch pose {
    case "walk", "run": let q = pose == "run" ? 30.0 : 18; arm(20 + L, 22 + L + w * q, e, 22 + L + w * q * 1.6, e - 28 + (pose == "run" ? 26 : 0))
    case "offer": arm(20, 46, e + 8, 76, e + 16 + g * 0.4)
    case "refuse": arm(20, 48, e + 14, 60, sh + 14 + g * 0.5)
    case "cheer": arm(20, 42, sh + 18, 34 - g, sh + 58)
    case "cry", "slump": arm(20 + L, 44 + L, e + 6, 14 + L, sh + 16)
    case "talk", "sitTalk": arm(20, 44, e + 2, 60, e + 14 + (mouth != nil ? g * 2 : 0))
    case "comfort": arm(20, 48, sh - 16, 80, sh - 12)
    case "hold": arm(20, 40, e - 2, 34, e + 16)
    default: arm(21 + L * 0.7, 30 + L, e, 27 + L, e - 32)
    }
    // head
    let down = pose == "slump" || face == "ashamed", hx = L * 1.25 + (down ? 5 : 0), hy = sh + 38 - (down ? 7 : 0), hair = col(k.hair)
    if k.style == "long" { p.rect(hx - 34, hy - 46, 30, 66, hair, 14) }
    if k.style == "bun" { p.oval(hx - 24, hy + 20, 15, 15, hair) }
    if k.style == "curly" { for i in 0..<9 { let r = 2.9 - Double(i) * 0.31; p.oval(hx + 27 * cos(r) - 2, hy + 9 + 24 * sin(r), 13, 13, hair) } }
    p.oval(hx, hy, 27, 30, skin); p.oval(hx - 23, hy - 2, 6, 8, skin)
    c.saveGState(); c.addEllipse(in: CGRect(x: hx - 28, y: hy - 31, width: 56, height: 63)); c.clip()
    switch k.style {
    case "cap": p.rect(hx - 30, hy + 9, 60, 30, hair)
    case "parted": p.poly([(hx - 30, hy + 34), (hx - 30, hy - 4), (hx - 16, hy + 14), (hx + 12, hy + 12), (hx + 30, hy + 20), (hx + 30, hy + 34)], hair)
    case "long", "bun": p.poly([(hx - 30, hy + 34), (hx - 30, hy - 12), (hx - 14, hy + 13), (hx + 30, hy + 10), (hx + 30, hy + 34)], hair)
    default: p.poly([(hx - 30, hy + 34), (hx - 30, hy + 2), (hx - 20, hy + 13), (hx + 30, hy + 14), (hx + 30, hy + 34)], hair)
    }
    c.restoreGState()
    if k.style == "cap" { p.rect(hx + 8, hy + 8, 36, 7, hair, 3) }
    let ink = col("#241c1a"), blink = (t + x / 90).truncatingRemainder(dividingBy: 3.7) < 0.13, ey = hy + (down ? -3 : 1)
    for ex in [hx + 1, hx + 17] {
        if blink || face == "cry" || down { p.line([(ex - 4, ey), (ex + 4, ey)], 2.4, ink) } else { p.oval(ex, ey, 3, 4, ink) }
        let b = (face == "sad" || face == "cry" || face == "worried" || down) ? (ex < hx + 9 ? 3.0 : -3.0) : 0
        p.line([(ex - 5, ey + 10 - b * (ex < hx + 9 ? 1 : -1) * 0.5), (ex + 5, ey + 10 + b * (ex < hx + 9 ? 1 : -1) * 0.5)], 2.4, ink)
    }
    if k.glasses == true { c.setStrokeColor(ink); c.setLineWidth(1.8); for ex in [hx + 1, hx + 17] { c.strokeEllipse(in: CGRect(x: ex - 7, y: ey - 7, width: 14, height: 14)) } }
    let my = hy - 14
    if let m = mouth { p.oval(hx + 9, my - 1, 8.5 - 1.5 * m, 1.4 + 7.5 * m, col("#5a1f22")); if m > 0.45 { p.oval(hx + 9, my - 3 - 3 * m, 4, 1.6 + m, col("#c9696b")) } }
    else if face == "happy" { p.curve((hx + 1, my + 2), (hx + 9, my - 6), (hx + 17, my + 2), 2.6, ink) }
    else if ["sad", "cry", "worried", "ashamed"].contains(face) { p.curve((hx + 2, my - 2), (hx + 9, my + 4), (hx + 16, my - 2), 2.6, ink) }
    else { p.line([(hx + 3, my), (hx + 15, my)], 2.6, ink) }
    if face == "cry" { let d = (t * 26).truncatingRemainder(dividingBy: 26); p.oval(hx + 18, ey - 5 - d, 2.4, 4, col("#8fd0f0")) }
    // the grip: dark strands that wind up the body
    let grip = ramp(a.grip, u)
    if grip > 0 {
        for i in 0..<Int(grip * 9 + 0.5) { let y = 14 + Double(i) * 19, q = 34 + 5 * sin(t * 1.5 + Double(i))
            p.curve((-q, y), (0, y + 25 * (i % 2 == 0 ? 1 : -1)), (q, y + 9), 6, col("#1b1626", 0.72)) }
    }
}

// ------------------------------------------------------------- sound
func speak(_ text: String, _ voice: String, _ rate: Int) -> [Float] {
    let f = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString + ".wav")
    let q = Process(); q.executableURL = URL(fileURLWithPath: "/usr/bin/say")
    q.arguments = ["-v", voice, "-r", String(rate), "-o", f.path, "--file-format=WAVE", "--data-format=LEF32@22050", text]
    do { try q.run(); q.waitUntilExit()
        defer { try? FileManager.default.removeItem(at: f) }
        let a = try AVAudioFile(forReading: f), b = AVAudioPCMBuffer(pcmFormat: a.processingFormat, frameCapacity: AVAudioFrameCount(a.length))!
        try a.read(into: b); return Array(UnsafeBufferPointer(start: b.floatChannelData![0], count: Int(b.frameLength)))
    } catch { fail("voice '\(voice)' failed: \(error)") }
}
/// Play faster or slower than recorded: moves the pitch and the length together.
func shift(_ s: [Float], _ by: Double) -> [Float] {
    if by == 1 || s.isEmpty { return s }
    return (0..<Int(Double(s.count) / by)).map { i in
        let q = Double(i) * by, a = min(Int(q), s.count - 1), b = min(a + 1, s.count - 1), f = Float(q - Double(a))
        return s[a] * (1 - f) + s[b] * f
    }
}
// scene -1 title, -2 end card; lead = how long before the voice the caption, name and camera arrive
struct Cue { var scene: Int; var line: Int; var start: Double; var end: Double; var lead: Double; var who: String? }
struct Span { var scene: Int; var start: Double; var end: Double }
var audio: [Float] = [], cues: [Cue] = [], spans: [Span] = []
func pad(_ s: Double) { audio += [Float](repeating: 0, count: Int(s * RATE)) }
var clock: Double { Double(audio.count) / RATE }
func say(_ scene: Int, _ i: Int, _ text: String, _ v: String?) {
    let who = v ?? "n"
    guard let voice = film.voices[who] else { fail("no voice '\(who)'") }
    let turn = scene >= 0 && (cues.last?.scene == scene ? cues.last!.who : nil) != v
    if turn { pad(0.7) }  // a new speaker: the camera and the name get there before the voice does
    let by = film.pitch?[who] ?? 1, rate = Double(film.rate ?? 165) * (film.pace?[who] ?? 1)
    let s = shift(speak(text, voice, Int(rate / by)), by), start = clock
    if Double(s.count) / RATE < 0.4 { fail("voice '\(voice)' returned no speech for: \(text)") }
    audio += s; cues.append(Cue(scene: scene, line: i, start: start, end: clock, lead: turn ? 0.75 : 0.15, who: v)); pad(0.7)
}
// two speakers with one voice need clearly different pitches (same number as MIN_PITCH_STEP in lsb/film.py)
let minPitchStep = 1.05
let speakers = Set(film.scenes.flatMap { $0.lines.compactMap { $0.v } }).union(["n"])
let heard = speakers.sorted().map { ($0, film.voices[$0] ?? "", film.pitch?[$0] ?? 1) }.sorted { ($0.1, $0.2) < ($1.1, $1.2) }
for (a, b) in zip(heard, heard.dropFirst()) where a.1 == b.1 && b.2 / a.2 < minPitchStep {
    fail("'\(a.0)' and '\(b.0)' sound the same: give them different voices, or pitches at least a tenth apart")
}
pad(0.6); say(-1, 0, film.intro, nil); pad(0.5); spans.append(Span(scene: -1, start: 0, end: clock))
for (i, sc) in film.scenes.enumerated() {
    for v in sc.lines.compactMap({ $0.v }) {
        if v == "n" { fail("scene \(i): 'n' is the narrator; leave \"v\" out") }
        if sc.actors?.contains(where: { $0.who == v }) != true { fail("scene \(i): '\(v)' speaks but is not in the scene") }
        if film.cast[v]?.name == nil { fail("'\(v)' speaks but has no name to show") }
    }
    let a = clock; pad(0.5); for (j, l) in sc.lines.enumerated() { say(i, j, l.t, l.v) }; pad(0.35); spans.append(Span(scene: i, start: a, end: clock))
}
do { let a = clock; pad(0.4); say(-2, 0, film.outro, nil); pad(2.2); spans.append(Span(scene: -2, start: a, end: clock)) }
let total = clock
// how loud the voice is at each frame, so that mouths open with the words
let loud: [Double] = {
    let n = Int(RATE / FPS), r = stride(from: 0, to: audio.count, by: n).map { i -> Double in
        let q = audio[i..<min(i + n, audio.count)]; return (q.reduce(0) { $0 + Double($1 * $1) } / Double(q.count)).squareRoot() }
    let top = r.sorted()[Int(Double(r.count) * 0.95)]
    return r.map { min(1, $0 / max(top, 0.001)) }
}()
// a quiet pad under the voice: minor for hard scenes, major for warm ones
var phase = [Double](repeating: 0, count: 4), level = 0.0, freq = [110.0, 164.8, 220, 261.6]
var si = 0
for n in audio.indices {
    let t = Double(n) / RATE
    while si < spans.count - 1 && t >= spans[si].end { si += 1 }
    let m = spans[si].scene >= 0 ? (film.scenes[spans[si].scene].mood ?? "calm") : "calm"
    let want = m == "dark" ? [98.0, 146.8, 196, 233.1] : (m == "warm" ? [130.8, 196, 261.6, 329.6] : [110.0, 164.8, 220, 277.2])
    var v = 0.0
    for q in 0..<4 { freq[q] += (want[q] - freq[q]) * 0.00006; phase[q] += 2 * .pi * freq[q] / RATE; v += sin(phase[q]) * (1 + 0.4 * sin(t * (0.5 + Double(q) * 0.17))) }
    level += ((t > total - 2 ? 0 : 0.014) - level) * 0.00008
    audio[n] = max(-1, min(1, audio[n] * 0.95 + Float(v * level)))
}

// ------------------------------------------------------------- frames
/// The speaker's name on a tab in their own colour, with a pointer up towards them.
func tab(_ p: P, _ k: Cast, _ x: Double, _ a: Double) {
    let own = k.name ?? "", en = k.name_en ?? own
    let name: String = en == own ? own : own + " · " + en
    let rgb = col(k.top).components ?? [0, 0, 0, 1]
    let bright: Double = Double(rgb[0]) * 0.3 + Double(rgb[1]) * 0.59 + Double(rgb[2]) * 0.11
    let light = bright > 0.52
    let ink = col(light ? "#14171c" : "#ffffff"), w = attr(name, 23, ink, true, true).size().width + 44
    let left = min(max(x - w / 2, 24), W - 24 - w), tip = min(max(x, left + 24), left + w - 24)
    p.c.saveGState(); defer { p.c.restoreGState() }; p.c.setAlpha(a)
    p.rect(0, 146, W, 6, col(k.top))
    p.poly([(tip - 15, 188), (tip + 15, 188), (tip, 210)], col(k.top)); p.rect(left, 150, w, 40, col(k.top), 9)
    p.text(name, CGRect(x: left, y: 147, width: w, height: 46), 23, ink, bold: true)
}
func caption(_ p: P, _ main: String, _ en: String?) {
    p.rect(0, 0, W, 150, col("#14171c", 0.94))
    if let en = en, en != main {
        p.text(main, CGRect(x: 50, y: 54, width: W - 100, height: 90), 29, col("#ffffff"), bold: true)
        p.text(en, CGRect(x: 50, y: 6, width: W - 100, height: 46), 18, col("#b9c2cc"))
    } else { p.text(main, CGRect(x: 50, y: 10, width: W - 100, height: 130), 31, col("#ffffff"), bold: true) }
}
func badge(_ p: P) {
    let a = attr(film.badge, 17, col("#ffffff"), true, false), w = a.size().width
    p.rect(18, H - 48, w + 28, 32, col("#14171c", 0.72), 8)
    p.text(film.badge, CGRect(x: 32, y: H - 47, width: w + 6, height: 30), 17, col("#ffffff"), bold: true, center: false)
}
func frame(_ c: CGContext, _ t: Double) {
    let p = P(c: c), sp = spans.first { t < $0.end } ?? spans.last!
    let u = (t - sp.start) / (sp.end - sp.start)
    if sp.scene < 0 {
        p.rect(0, 0, W, H, col("#1d2530")); p.oval(W / 2, 430, 330 + 8 * sin(t), 330 + 8 * sin(t), col("#2b3a4a"))
        if sp.scene == -1 {
            p.text(film.title, CGRect(x: 100, y: 390, width: W - 200, height: 170), 50, col("#ffffff"), bold: true)
            if film.title_en != film.title { p.text(film.title_en, CGRect(x: 100, y: 335, width: W - 200, height: 46), 25, col("#b9c2cc")) }
            caption(p, film.intro, film.intro_en)
        } else {
            p.text(film.outro, CGRect(x: 120, y: 300, width: W - 240, height: 270), 36, col("#ffffff"), bold: true)
            if film.outro_en != film.outro { p.text(film.outro_en, CGRect(x: 120, y: 150, width: W - 240, height: 130), 22, col("#b9c2cc")) }
        }
    } else {
        let sc = film.scenes[sp.scene], mine = cues.filter { $0.scene == sp.scene }
        let at = mine.lastIndex { t >= $0.start - $0.lead } ?? 0, cue = mine[at], line = sc.lines[cue.line]
        let mouth = t >= cue.start && t < cue.end ? loud[min(Int(t * FPS), loud.count - 1)] : 0
        // whoever speaks gets the camera and the light; both ease over as the turn changes
        let turn = ease((t - cue.start + cue.lead) / 0.6)
        var weight: [String: Double] = [:]
        if let who = cue.who { weight[who, default: 0] += turn }
        if at > 0, let who = mine[at - 1].who { weight[who, default: 0] += 1 - turn }
        let near = weight.values.reduce(0, +)
        var cx = 0.0, cy = 0.0
        for (who, w) in weight {
            let a = sc.actors!.first { $0.who == who }!, low = ["sit", "slump", "sitTalk"].contains(a.pose)
            cx += w * min(max(ramp(a.x, u), 440), W - 440); cy += w * (low ? 415 : 450)
        }
        cx += (1 - near) * W / 2; cy += (1 - near) * 330
        let z = lerp(ramp(sc.zoom, u, 1), 1.5, near), mid = lerp(330, 435, near)
        func camera(_ draw: () -> Void) {
            c.saveGState(); c.translateBy(x: W / 2, y: mid); c.scaleBy(x: z, y: z); c.translateBy(x: -cx, y: -cy); draw(); c.restoreGState()
        }
        func says(_ a: Actor) -> Double? { a.who == cue.who ? mouth : nil }
        camera {
            backdrop(p, sc.bg, t)
            for o in sc.props ?? [] where o.front != true { prop(p, o, t) }
            for a in sc.actors ?? [] { person(p, a, t, u, mouth: says(a)) }
            for o in sc.props ?? [] where o.front == true { prop(p, o, t) }
        }
        let d = max(ramp(sc.shade, u), (sc.mood == "dark" ? 0.45 : 0.2) * near); if d > 0 { p.rect(0, 150, W, H - 150, col("#0d0a18", d)) }
        if near > 0 { camera {
            for a in sc.actors ?? [] { if let w = weight[a.who] {
                c.saveGState(); c.setAlpha(w); c.beginTransparencyLayer(auxiliaryInfo: nil)
                person(p, a, t, u, mouth: says(a)); c.endTransparencyLayer(); c.restoreGState()
            } }
            for o in sc.props ?? [] where o.front == true { prop(p, o, t) }
        } }
        if let who = cue.who {
            caption(p, "“\(line.t)”", line.en.map { "“\($0)”" })
            let x = ramp(sc.actors!.first { $0.who == who }!.x, u)
            tab(p, film.cast[who]!, W / 2 + (x - cx) * z, turn)
        } else { caption(p, line.t, line.en) }
    }
    badge(p)
    let edge = min(t - sp.start, sp.end - t); if edge < 0.3 { p.rect(0, 0, W, H, col("#0d0f13", 1 - max(0, edge) / 0.3)) }
}
func context(_ data: UnsafeMutableRawPointer?, _ row: Int) -> CGContext {
    CGContext(data: data, width: Int(W), height: Int(H), bitsPerComponent: 8, bytesPerRow: row, space: CGColorSpaceCreateDeviceRGB(),
              bitmapInfo: CGImageAlphaInfo.premultipliedFirst.rawValue | CGBitmapInfo.byteOrder32Little.rawValue)!
}
if let dir = stills {
    try? FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true)
    let times = cues.map { "\($0.scene)\t\($0.line)\t\($0.who ?? "-")\t\($0.start)\t\($0.end)" }
    try! times.joined(separator: "\n").write(toFile: "\(dir)/cues.tsv", atomically: true, encoding: .utf8)
    for (i, s) in spans.enumerated() {
        let c = context(nil, 0); frame(c, lerp(s.start, s.end, 0.62))
        try! NSBitmapImageRep(cgImage: c.makeImage()!).representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: "\(dir)/\(String(format: "%02d", i)).png"))
    }
}

// ------------------------------------------------------------- write the file
let out = URL(fileURLWithPath: args[2]); try? FileManager.default.removeItem(at: out)
let writer = try! AVAssetWriter(outputURL: out, fileType: .mp4)
let vin = AVAssetWriterInput(mediaType: .video, outputSettings: [AVVideoCodecKey: AVVideoCodecType.h264, AVVideoWidthKey: Int(W), AVVideoHeightKey: Int(H),
    AVVideoCompressionPropertiesKey: [AVVideoAverageBitRateKey: 260_000, AVVideoMaxKeyFrameIntervalKey: 90, AVVideoProfileLevelKey: AVVideoProfileLevelH264HighAutoLevel]])
let ain = AVAssetWriterInput(mediaType: .audio, outputSettings: [AVFormatIDKey: kAudioFormatMPEG4AAC, AVSampleRateKey: RATE, AVNumberOfChannelsKey: 1, AVEncoderBitRateKey: 40_000])
let adaptor = AVAssetWriterInputPixelBufferAdaptor(assetWriterInput: vin, sourcePixelBufferAttributes: [kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA,
    kCVPixelBufferWidthKey as String: Int(W), kCVPixelBufferHeightKey as String: Int(H)])
writer.add(vin); writer.add(ain); writer.startWriting(); writer.startSession(atSourceTime: .zero)
let group = DispatchGroup()
let frames = Int(total * FPS); var fi = 0
group.enter()
vin.requestMediaDataWhenReady(on: DispatchQueue(label: "video")) {
    while vin.isReadyForMoreMediaData {
        if fi >= frames { vin.markAsFinished(); group.leave(); return }
        autoreleasepool {
            var b: CVPixelBuffer?; CVPixelBufferPoolCreatePixelBuffer(nil, adaptor.pixelBufferPool!, &b)
            CVPixelBufferLockBaseAddress(b!, []); frame(context(CVPixelBufferGetBaseAddress(b!), CVPixelBufferGetBytesPerRow(b!)), Double(fi) / FPS)
            CVPixelBufferUnlockBaseAddress(b!, []); adaptor.append(b!, withPresentationTime: CMTime(value: Int64(fi), timescale: Int32(FPS)))
        }
        fi += 1
    }
}
var ai = 0
let fmt = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: RATE, channels: 1, interleaved: true)!
group.enter()
ain.requestMediaDataWhenReady(on: DispatchQueue(label: "audio")) {
    while ain.isReadyForMoreMediaData {
        let n = min(8192, audio.count - ai)
        if n <= 0 { ain.markAsFinished(); group.leave(); return }
        var block: CMBlockBuffer?; let bytes = n * 4
        CMBlockBufferCreateWithMemoryBlock(allocator: nil, memoryBlock: nil, blockLength: bytes, blockAllocator: nil, customBlockSource: nil, offsetToData: 0, dataLength: bytes, flags: 0, blockBufferOut: &block)
        audio.withUnsafeBufferPointer { q in _ = CMBlockBufferReplaceDataBytes(with: q.baseAddress! + ai, blockBuffer: block!, offsetIntoDestination: 0, dataLength: bytes) }
        var sb: CMSampleBuffer?
        CMAudioSampleBufferCreateReadyWithPacketDescriptions(allocator: nil, dataBuffer: block!, formatDescription: fmt.formatDescription, sampleCount: n,
            presentationTimeStamp: CMTime(value: Int64(ai), timescale: Int32(RATE)), packetDescriptions: nil, sampleBufferOut: &sb)
        ain.append(sb!); ai += n
    }
}
group.wait()
let done = DispatchSemaphore(value: 0); writer.finishWriting { done.signal() }; done.wait()
if writer.status != .completed { fail("write failed: \(String(describing: writer.error))") }
if !overflow.isEmpty { fail("text did not fit its box:\n- " + overflow.sorted().joined(separator: "\n- ")) }
print("\(out.lastPathComponent): \(Int(total)) s, \(film.scenes.count) scenes, \((try! FileManager.default.attributesOfItem(atPath: out.path)[.size] as! Int) / 1024) KB")
