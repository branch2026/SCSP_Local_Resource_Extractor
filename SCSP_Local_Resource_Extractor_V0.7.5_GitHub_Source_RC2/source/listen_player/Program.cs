using System.Text;
using System.Text.Json;
using SCSPMusicPlayer;
using NAudio.Wave;
// One serialized command channel. No network, no game-resource decoding or WAV export.
Console.InputEncoding = new UTF8Encoding(false);
Console.OutputEncoding = new UTF8Encoding(false);
using var audio = new Audio();
float volume = 0.7f;
bool repeat = false;
string? line;
while ((line = Console.ReadLine()) != null) {
    try {
        using var doc = JsonDocument.Parse(line);
        var req = doc.RootElement;
        var cmd = req.GetProperty("cmd").GetString();
        switch (cmd) {
            case "open":
                var path = req.GetProperty("path").GetString() ?? throw new InvalidDataException("Missing path");
                if (!Path.IsPathFullyQualified(path) || !File.Exists(path) || Path.GetExtension(path).ToLowerInvariant() != ".wav") throw new InvalidDataException("Invalid WAV path");
                audio.Open(path, volume); break;
            case "play": audio.Play(); break;
            case "pause": audio.Pause(); break;
            case "seek": audio.Seek(req.GetProperty("fraction").GetDouble()); break;
            case "volume": volume = Math.Clamp(req.GetProperty("value").GetSingle(),0,1); audio.Volume(volume); break;
            case "repeat": repeat = req.GetProperty("value").GetBoolean(); break;
            case "status": break;
            case "close": audio.Close(); break;
            case "quit": audio.Close(); Console.WriteLine("{\"ok\":true}"); return;
            default: throw new InvalidDataException("Unknown command");
        }
        var end = audio.PollEnd(repeat);
        if (end == EndAction.Failed) throw new IOException("Playback failed", audio.LastError);
        Console.WriteLine(JsonSerializer.Serialize(new { ok=true, loaded=audio.Loaded, position=audio.Position.TotalSeconds, duration=audio.Duration.TotalSeconds, state=audio.State.ToString(), ended=audio.Ended }));
    } catch (Exception ex) {
        Console.WriteLine(JsonSerializer.Serialize(new {ok=false, error=ex.Message}));
    }
}
