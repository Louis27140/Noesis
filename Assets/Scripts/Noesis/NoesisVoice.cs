using System;
using System.Collections;
using System.Collections.Generic;
using System.Net.WebSockets;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using UnityEngine;
using UnityEngine.InputSystem;

public class NoesisVoice : MonoBehaviour
{
    [Header("Settings")]
    public string serverUrl = "ws://localhost:9090";
    public InputAction pushToTalkAction;
    public int sampleRate = 16000;

    [Header("References")]
    public AudioSource audioSource;
    public TMPro.TextMeshProUGUI subtitleText;

    private ClientWebSocket _ws;
    private AudioClip _recording;
    private bool _isRecording = false;
    private CancellationTokenSource _cts;

    async void Start()
    {
        _cts = new CancellationTokenSource();
        _ws = new ClientWebSocket();
        await _ws.ConnectAsync(new Uri(serverUrl), _cts.Token);
        Debug.Log("[Noesis] Connected to Whisper server");
        _ = ReceiveLoop();
    }

    void OnEnable() => pushToTalkAction.Enable();
    void OnDisable() => pushToTalkAction.Disable();

    void Update()
    {
        if (pushToTalkAction.WasPressedThisFrame()) StartRecording();
        if (pushToTalkAction.WasReleasedThisFrame()) _ = StopAndSend();
    }

    void StartRecording()
    {
        _recording = Microphone.Start(null, false, 10, sampleRate);
        _isRecording = true;
        Debug.Log("[Noesis] Recording...");
    }

    async Task StopAndSend()
    {
        if (!_isRecording) return;
        _isRecording = false;

        int pos = Microphone.GetPosition(null);
        Microphone.End(null);

        float[] samples = new float[pos * _recording.channels];
        _recording.GetData(samples, 0);

        // Convertit en bytes float32
        byte[] bytes = new byte[samples.Length * 4];
        Buffer.BlockCopy(samples, 0, bytes, 0, bytes.Length);

        await _ws.SendAsync(new ArraySegment<byte>(bytes), WebSocketMessageType.Binary, true, _cts.Token);
        await _ws.SendAsync(new ArraySegment<byte>(Encoding.UTF8.GetBytes("END")), WebSocketMessageType.Binary, true, _cts.Token);
        Debug.Log("[Noesis] Audio sent");
    }

    async Task ReceiveLoop()
    {
        var buffer = new byte[1024 * 64];
        var fullMessage = new List<byte>();

        while (_ws.State == WebSocketState.Open)
        {
            fullMessage.Clear();
            WebSocketReceiveResult result;

            do
            {
                result = await _ws.ReceiveAsync(new ArraySegment<byte>(buffer), _cts.Token);
                fullMessage.AddRange(new ArraySegment<byte>(buffer, 0, result.Count));
            } while (!result.EndOfMessage);

            var data = fullMessage.ToArray();

            if (data.Length == 0) continue;

            // Texte
            if (result.MessageType == WebSocketMessageType.Text)
            {
                string text = Encoding.UTF8.GetString(data);
                if (text == "END_AUDIO") continue;
                Debug.Log($"[Noesis] {text}");
                if (subtitleText != null)
                    UnityMainThread.Post(() => subtitleText.text = text);
            }
            // Audio WAV
            else if (result.MessageType == WebSocketMessageType.Binary)
            {
                var wavCopy = data;
                UnityMainThread.Post(() => PlayWav(wavCopy));
            }
        }
    }

    void PlayWav(byte[] wav)
    {
        if (wav == null || wav.Length < 44)
        {
            Debug.LogError($"[Noesis] WAV invalide, taille: {wav?.Length}");
            return;
        }

        int sr = BitConverter.ToInt32(wav, 24);
        float[] samples = ConvertWavToFloat(wav);
        AudioClip clip = AudioClip.Create("NoesisReply", samples.Length, 1, sr, false);
        clip.SetData(samples, 0);
        audioSource.clip = clip;
        audioSource.Play();
    }

    float[] ConvertWavToFloat(byte[] wav)
    {
        int dataOffset = 12;
        while (dataOffset + 8 < wav.Length)
        {
            string chunkId = Encoding.ASCII.GetString(wav, dataOffset, 4);
            int chunkSize = BitConverter.ToInt32(wav, dataOffset + 4);
            dataOffset += 8;
            if (chunkId == "data") break;
            dataOffset += chunkSize;
        }

        if (dataOffset >= wav.Length)
        {
            Debug.LogError("[Noesis] WAV data chunk non trouvé");
            return new float[0];
        }

        int sampleCount = (wav.Length - dataOffset) / 2;
        float[] samples = new float[sampleCount];
        for (int i = 0; i < sampleCount; i++)
        {
            short s = BitConverter.ToInt16(wav, dataOffset + i * 2);
            samples[i] = s / 32768f;
        }
        return samples;
    }

    void OnDestroy()
    {
        _cts.Cancel();
        _ws?.Dispose();
    }
}