using System.Diagnostics;
using NAudio.Wave;
namespace SCSPMusicPlayer;
public sealed class Audio : IDisposable {
    WaveOutEvent? output; AudioFileReader? reader; string? sourcePath;
    bool pausedAfterSeek, endArmed, started, ended;
    sealed class Completion { public int Result; public Exception? Error; }
    Completion? completion;
    int Result => completion is { } signal ? System.Threading.Volatile.Read(ref signal.Result) : 0;
    public bool Ended => ended || (endArmed && State == PlaybackState.Stopped && Result == 1);
    public Exception? LastError { get; private set; }
    public TimeSpan Position => Ended ? Duration : (reader?.CurrentTime ?? TimeSpan.Zero);
    public TimeSpan Duration => reader?.TotalTime ?? TimeSpan.Zero;
    public bool Loaded => reader != null;
    public PlaybackState State => pausedAfterSeek ? PlaybackState.Paused : (output?.PlaybackState ?? PlaybackState.Stopped);
    public void Open(string path,float volume) {
        Close();try {
            reader=new AudioFileReader(path);output=new WaveOutEvent();
            var signal=new Completion();completion=signal;
            // Keep each completion separate so stale events cannot end a new output.
            output.PlaybackStopped+=(_,e)=>{
                signal.Error=e.Exception;
                System.Threading.Interlocked.Exchange(ref signal.Result,e.Exception==null?1:2);
            };
            output.Init(reader);output.Volume=volume;sourcePath=path;
        }catch{Close();throw;}
    }
    public void Play(){
        if(reader==null||output==null||sourcePath==null||State==PlaybackState.Playing)return;
        // Restart with a fresh output if a playback worker has stopped (even before its callback).
        if(Ended || (started && output.PlaybackState==PlaybackState.Stopped) || (reader.Length>0 && reader.Position>=reader.Length)){
            var path=sourcePath;var volume=output.Volume;Open(path,volume);
        }
        pausedAfterSeek=false;ended=false;LastError=null;
        if(completion is { } signal)System.Threading.Interlocked.Exchange(ref signal.Result,0);
        endArmed=true;started=true;
        try{output!.Play();}catch{Close();throw;}
    }
    public void Pause(){if(output?.PlaybackState==PlaybackState.Playing)output.Pause();}
    public void Stop(){
        // Internal reset only; do not reuse a stopped worker or consume it as natural EOF.
        if(sourcePath!=null&&output!=null){var path=sourcePath;var volume=output.Volume;Open(path,volume);}
    }
    // UI-thread consumer. Natural completion is determined by the stopped notification,
    // not by exact byte position (which can differ at the last decoded frame).
    public EndAction PollEnd(bool repeat){
        var action=PlaybackEndPolicy.Decide(endArmed,State==PlaybackState.Stopped,Result,repeat);
        if(action==EndAction.None)return action;
        endArmed=false;
        if(action==EndAction.Failed){LastError=completion?.Error;return action;}
        ended=true;
        if(action==EndAction.Repeat&&sourcePath!=null&&output!=null){
            var path=sourcePath;var volume=output.Volume;Open(path,volume);Play();
        }
        return action;
    }
    public void Seek(double fraction){
        if(reader==null||output==null||sourcePath==null)return;
        fraction=Math.Clamp(fraction,0,1);
        var previousState=State;var path=sourcePath;var volume=output.Volume;
        var target=TimeSpan.FromTicks((long)(Duration.Ticks*fraction));
        Open(path,volume);
        try{
            // Keep SCSP's manual-end contract: no automatic repeat, and paused stays paused.
            if(fraction>=1){ended=true;pausedAfterSeek=previousState==PlaybackState.Paused;return;}
            reader!.CurrentTime=target;
            if(reader.Length>0&&reader.Position>=reader.Length){ended=true;pausedAfterSeek=previousState==PlaybackState.Paused;return;}
            if(previousState==PlaybackState.Playing)Play();
            else pausedAfterSeek=previousState==PlaybackState.Paused;
        }catch{Close();throw;}
    }
    public void Volume(float value){if(output!=null)output.Volume=value;}
    public void Close(){endArmed=false;completion=null;output?.Dispose();output=null;reader?.Dispose();reader=null;sourcePath=null;pausedAfterSeek=false;started=false;ended=false;LastError=null;}
    public void Dispose()=>Close();

}
