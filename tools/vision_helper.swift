// snapsort-vision — tiny Apple Vision OCR helper for SnapSort.
//
// Usage:  snapsort-vision [--json] <image path> [more images ...]
//
// Prints one JSON object per recognised line:
//   {"text":"Team leaderboard standings","confidence":0.98,
//    "x":120.0,"y":96.0,"width":640.0,"height":21.0,"image":"/path.png"}
//
// Everything happens on the device. Vision does no networking. Build:
//   swiftc -O -o ~/Library/Application\ Support/SnapSort/bin/snapsort-vision \
//          tools/vision_helper.swift -framework Vision -framework AppKit
//
// Exit codes: 0 ok, 2 bad arguments, 3 image could not be decoded, 4 Vision error.

import Foundation
import Vision
import AppKit

func jsonEscape(_ raw: String) -> String {
    var out = ""
    for scalar in raw.unicodeScalars {
        switch scalar {
        case "\"": out += "\\\""
        case "\\": out += "\\\\"
        case "\n": out += "\\n"
        case "\r": out += "\\r"
        case "\t": out += "\\t"
        default:
            if scalar.value < 0x20 {
                out += String(format: "\\u%04x", scalar.value)
            } else {
                out.unicodeScalars.append(scalar)
            }
        }
    }
    return out
}

func loadCGImage(at path: String) -> CGImage? {
    guard let image = NSImage(contentsOfFile: path) else { return nil }
    var rect = CGRect(origin: .zero, size: image.size)
    return image.cgImage(forProposedRect: &rect, context: nil, hints: nil)
}

func recognize(path: String, wantsJSON: Bool) -> Int32 {
    guard let cgImage = loadCGImage(at: path) else {
        FileHandle.standardError.write("cannot read image: \(path)\n".data(using: .utf8)!)
        return 3
    }

    let request = VNRecognizeTextRequest()
    request.recognitionLevel = .accurate
    request.usesLanguageCorrection = true
    request.recognitionLanguages = ["en-US"]
    request.minimumTextHeight = 0.004

    let handler = VNImageRequestHandler(cgImage: cgImage, options: [:])
    do {
        try handler.perform([request])
    } catch {
        FileHandle.standardError.write("vision error: \(error)\n".data(using: .utf8)!)
        return 4
    }

    guard let observations = request.results else { return 0 }
    let imageHeight = CGFloat(cgImage.height)

    for observation in observations {
        guard let candidate = observation.topCandidates(1).first else { continue }
        let box = observation.boundingBox  // normalised, origin bottom-left
        let x = box.minX * CGFloat(cgImage.width)
        let width = box.width * CGFloat(cgImage.width)
        let height = box.height * imageHeight
        let y = (1.0 - box.maxY) * imageHeight  // convert to top-left origin
        if wantsJSON {
            let line = String(
                format: "{\"text\":\"%@\",\"confidence\":%.4f,\"x\":%.2f,\"y\":%.2f,\"width\":%.2f,\"height\":%.2f,\"image\":\"%@\"}\n",
                jsonEscape(candidate.string),
                Double(candidate.confidence),
                Double(x), Double(y), Double(width), Double(height),
                jsonEscape(path)
            )
            print(line, terminator: "")
        } else {
            print(candidate.string)
        }
    }
    return 0
}

var wantsJSON = false
var paths: [String] = []
for argument in CommandLine.arguments.dropFirst() {
    switch argument {
    case "--json": wantsJSON = true
    case "--help", "-h":
        print("usage: snapsort-vision [--json] <image> [more images ...]")
        exit(0)
    default: paths.append(argument)
    }
}

guard !paths.isEmpty else {
    FileHandle.standardError.write("usage: snapsort-vision [--json] <image> [more images ...]\n".data(using: .utf8)!)
    exit(2)
}

var status: Int32 = 0
for path in paths {
    let code = recognize(path: path, wantsJSON: wantsJSON)
    if code != 0 { status = code }
}
exit(status)
