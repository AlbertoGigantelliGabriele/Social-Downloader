import Foundation
import CoreGraphics
import CoreMedia
import AVFoundation
import ScreenCaptureKit

func say(_ message: String) {
    FileHandle.standardOutput.write(Data((message + "\n").utf8))
}
func problem(_ message: String) -> NSError {
    NSError(domain: "SocialStudioCapture", code: 1,
            userInfo: [NSLocalizedDescriptionKey: message])
}

@available(macOS 15.0, *)
final class Events: NSObject, SCRecordingOutputDelegate, SCStreamDelegate {
    private let lock = NSLock()
    private var started = false
    private var finished = false
    private var stop = false
    private var failure: String?
    func snapshot() -> (Bool, Bool, Bool, String?) {
        lock.lock(); defer { lock.unlock() }
        return (started, finished, stop, failure)
    }
    func requestStop() { lock.lock(); stop = true; lock.unlock() }
    func fail(_ error: Error) {
        lock.lock(); failure = error.localizedDescription; lock.unlock()
    }
    func recordingOutputDidStartRecording(_ recordingOutput: SCRecordingOutput) {
        lock.lock(); started = true; lock.unlock()
        say("READY")
    }
    func recordingOutputDidFinishRecording(_ recordingOutput: SCRecordingOutput) {
        lock.lock(); finished = true; lock.unlock()
    }
    func recordingOutput(_ recordingOutput: SCRecordingOutput, didFailWithError error: Error) {
        fail(error)
    }
    func stream(_ stream: SCStream, didStopWithError error: Error) { fail(error) }
}

@main
struct Recorder {
    static func main() async {
        do {
            guard #available(macOS 15.0, *) else { throw problem("Richiede macOS 15 o successivo.") }
            try await record()
        } catch {
            FileHandle.standardError.write(Data((error.localizedDescription + "\n").utf8))
            exit(1)
        }
    }

    @available(macOS 15.0, *)
    static func record() async throws {
        let a = CommandLine.arguments
        guard a.count == 11,
              let sx = Double(a[2]), let sy = Double(a[3]),
              let x = Double(a[4]), let y = Double(a[5]),
              let w = Double(a[6]), let h = Double(a[7]),
              let fps = Int32(a[8]), [30, 60].contains(fps),
              let parentPID = Int32(a[10]),
              [sx, sy, x, y, w, h].allSatisfy({ $0.isFinite }),
              x >= 0, y >= 0, w >= 16, h >= 16
        else { throw problem("Parametri della registrazione non validi.") }
        let url = URL(fileURLWithPath: a[1])
        guard !FileManager.default.fileExists(atPath: url.path) else {
            throw problem("Il file di destinazione esiste già.")
        }
        let events = Events()
        DispatchQueue.global(qos: .userInitiated).async {
            // A line or EOF both request a clean finish, including parent termination.
            _ = readLine()
            events.requestStop()
        }
        let content = try await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: true)
        guard let display = content.displays.first(where: {
            CGDisplayBounds($0.displayID).contains(CGPoint(x: sx, y: sy))
        }) else { throw problem("Monitor non disponibile. Seleziona nuovamente l'area.") }
        let bounds = CGDisplayBounds(display.displayID)
        guard x + w <= bounds.width + 1, y + h <= bounds.height + 1 else {
            throw problem("Area fuori dal monitor. Selezionala nuovamente.")
        }
        let excluded = content.applications.filter {
            $0.processID == parentPID || $0.processID == ProcessInfo.processInfo.processIdentifier
        }
        let filter = SCContentFilter(display: display, excludingApplications: excluded, exceptingWindows: [])
        let config = SCStreamConfiguration()
        config.sourceRect = CGRect(x: x, y: y, width: w, height: h)
        let nativeScale = Double(filter.pointPixelScale)
        let scale = min(nativeScale, 4096.0 / max(w, h))
        config.width = max(2, Int(w * scale) / 2 * 2)
        config.height = max(2, Int(h * scale) / 2 * 2)
        config.minimumFrameInterval = CMTime(value: 1, timescale: fps)
        config.showsCursor = false
        config.capturesAudio = a[9] == "1"
        config.excludesCurrentProcessAudio = true
        config.sampleRate = 48000
        config.channelCount = 2
        let recordingConfig = SCRecordingOutputConfiguration()
        recordingConfig.outputURL = url
        recordingConfig.outputFileType = .mp4
        recordingConfig.videoCodecType = .h264
        let output = SCRecordingOutput(configuration: recordingConfig, delegate: events)
        let stream = SCStream(filter: filter, configuration: config, delegate: events)
        try stream.addRecordingOutput(output)
        try await stream.startCapture()
        let start = Date()
        while true {
            let (started, finished, stop, failure) = events.snapshot()
            if let failure = failure {
                try? await stream.stopCapture()
                throw problem(failure)
            }
            if finished { try? await stream.stopCapture(); return }
            if started && stop { break }
            if !started && Date().timeIntervalSince(start) > 20 {
                try? await stream.stopCapture()
                throw problem("Il registratore non ha ricevuto fotogrammi.")
            }
            try await Task.sleep(nanoseconds: 100_000_000)
        }
        try await stream.stopCapture()
        let deadline = Date().addingTimeInterval(30)
        while Date() < deadline {
            let (_, finished, _, failure) = events.snapshot()
            if let failure = failure { throw problem(failure) }
            if finished { return }
            try await Task.sleep(nanoseconds: 100_000_000)
        }
        throw problem("Finalizzazione del video non completata.")
    }
}
