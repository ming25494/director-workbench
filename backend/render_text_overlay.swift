import AppKit
import Foundation

// 轻量离线文字层渲染器：ffmpeg 无 drawtext/freetype 时的兜底，用 macOS AppKit 直接输出 1080×1920 PNG。
struct Spec: Decodable {
    let width: Int
    let height: Int
    let bg: String
    let accent: String
    let name: String
    let kicker: String
    let headline: String
    let points: [String]
    let price: String
    let priceY: Int
    let transparent: Bool
}

func color(_ hex: String, alpha: CGFloat = 1.0) -> NSColor {
    let s = hex.trimmingCharacters(in: CharacterSet(charactersIn: "#"))
    guard s.count == 6, let v = Int(s, radix: 16) else { return NSColor.black }
    return NSColor(
        calibratedRed: CGFloat((v >> 16) & 0xFF) / 255.0,
        green: CGFloat((v >> 8) & 0xFF) / 255.0,
        blue: CGFloat(v & 0xFF) / 255.0,
        alpha: alpha
    )
}

func centerText(_ text: String, font: NSFont, color: NSColor, y: CGFloat,
                width: CGFloat, box: Bool = false, boxColor: NSColor? = nil) {
    let para = NSMutableParagraphStyle()
    para.alignment = .center
    let attrs: [NSAttributedString.Key: Any] = [
        .font: font, .foregroundColor: color, .paragraphStyle: para,
        .strokeColor: NSColor.black.withAlphaComponent(0.55), .strokeWidth: 2.0,
    ]
    let attr = NSAttributedString(string: text, attributes: attrs)
    let size = attr.size()
    let x = (width - size.width) / 2
    let rect = NSRect(x: x, y: y, width: size.width, height: size.height)
    if box {
        let pad: CGFloat = 20
        let bg = boxColor ?? NSColor.black.withAlphaComponent(0.58)
        bg.setFill()
        NSBezierPath(roundedRect: rect.insetBy(dx: -pad, dy: -10), xRadius: 12, yRadius: 12).fill()
    }
    attr.draw(in: rect)
}

let args = CommandLine.arguments
guard args.count >= 3 else {
    fputs("usage: render_text_overlay <spec.json> <out.png>\n", stderr)
    exit(2)
}
let data = try Data(contentsOf: URL(fileURLWithPath: args[1]))
let spec = try JSONDecoder().decode(Spec.self, from: data)
let w = CGFloat(spec.width), h = CGFloat(spec.height)
let image = NSImage(size: NSSize(width: w, height: h))
image.lockFocus()
if !spec.transparent {
    color(spec.bg).setFill()
    NSRect(x: 0, y: 0, width: w, height: h).fill()
    color(spec.accent, alpha: 0.12).setFill()
    NSRect(x: 0, y: h - 460, width: w, height: 460).fill()
}
// AppKit 坐标原点在左下角，按设计稿自上而下换算
let top = { (y: CGFloat) -> CGFloat in h - y }
centerText(spec.name, font: NSFont.systemFont(ofSize: 40, weight: .medium),
           color: NSColor(calibratedWhite: 0.85, alpha: 1), y: top(150) - 46, width: w)
centerText(spec.kicker, font: NSFont.systemFont(ofSize: 54, weight: .bold),
           color: color(spec.accent), y: top(260) - 60, width: w, box: true)
centerText(spec.headline, font: NSFont.systemFont(ofSize: 92, weight: .heavy),
           color: .white, y: top(400) - 108, width: w, box: true)
for (i, p) in spec.points.enumerated() {
    centerText(p, font: NSFont.systemFont(ofSize: 52, weight: .semibold),
               color: .white, y: top(820 + CGFloat(i) * 140) - 60, width: w, box: true)
}
centerText(spec.price, font: NSFont.systemFont(ofSize: 78, weight: .heavy),
           color: color(spec.accent), y: top(CGFloat(spec.priceY)) - 90, width: w,
           box: true, boxColor: NSColor.black.withAlphaComponent(0.72))
image.unlockFocus()
guard let tiff = image.tiffRepresentation,
      let rep = NSBitmapImageRep(data: tiff),
      let png = rep.representation(using: .png, properties: [:]) else {
    fputs("render png failed\n", stderr)
    exit(3)
}
try png.write(to: URL(fileURLWithPath: args[2]))
print("OK")
