// Local macOS Vision transcript, one independently recoverable JSON file per page.
import Foundation
import Vision
import CoreGraphics
import ImageIO
import Darwin

let args = CommandLine.arguments
guard args.count == 5, let lo = Int(args[3]), let hi = Int(args[4]),
      let pdf = CGPDFDocument(URL(fileURLWithPath: args[1]) as CFURL) else { exit(2) }
let out = URL(fileURLWithPath: args[2])
try FileManager.default.createDirectory(at: out, withIntermediateDirectories: true)
for number in lo...min(hi, pdf.numberOfPages) {
    let target = out.appendingPathComponent(String(format: "%04d.json", number))
    if FileManager.default.fileExists(atPath: target.path) { continue }
    autoreleasepool {
        do {
            guard let page = pdf.page(at: number) else { return }
            let box = page.getBoxRect(.cropBox)
            let rotated = abs(page.rotationAngle) % 180 == 90
            let w = Int((rotated ? box.height : box.width) * 2.6)
            let h = Int((rotated ? box.width : box.height) * 2.6)
            guard w > 0, h > 0, w*h <= 24000000,
                  let ctx = CGContext(data: nil, width: w, height: h, bitsPerComponent: 8,
                                      bytesPerRow: w*4, space: CGColorSpaceCreateDeviceRGB(),
                                      bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue) else { return }
            let frame = CGRect(x: 0, y: 0, width: w, height: h)
            ctx.setFillColor(CGColor(gray: 1, alpha: 1)); ctx.fill(frame)
            ctx.scaleBy(x: 2.6, y: 2.6)
            let points = CGRect(x: 0, y: 0, width: CGFloat(w)/2.6, height: CGFloat(h)/2.6)
            ctx.concatenate(page.getDrawingTransform(.cropBox, rect: points, rotate: 0, preserveAspectRatio: true))
            ctx.drawPDFPage(page)
            let req = VNRecognizeTextRequest()
            req.recognitionLevel = .accurate
            req.recognitionLanguages = ["zh-Hans", "en-US"]
            req.usesLanguageCorrection = false
            guard let image = ctx.makeImage() else { return }
            try VNImageRequestHandler(cgImage: image).perform([req])
            let rows: [[String: Any]] = (req.results ?? []).compactMap { ob in
                guard let text = ob.topCandidates(1).first else { return nil }
                let b = ob.boundingBox
                return ["text": text.string, "conf": text.confidence,
                        "bbox": [b.minX,1-b.maxY,b.maxX,1-b.minY]]
            }
            let encoded = try JSONSerialization.data(withJSONObject: rows)
            try encoded.write(to: target, options: .atomic)
        } catch {
            fputs("Vision failed at page \(number): \(error.localizedDescription)\n", stderr)
        }
    }
}
