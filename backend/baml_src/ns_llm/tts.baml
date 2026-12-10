// Gemini TTS voice synthesizer + model cast registry (lab colors, logos, distinct voices).
// Voices are content-hashed and uploaded to Cloudflare R2 so the browser Noir Theater plays
// crisp real speech immediately with zero duplicate API spend.

class ModelVisualMeta {
    model_slug: string,
    display_label: string,
    lab: string,
    voice_id: string,
    voice_style: string,
}

const SPARE_VOICES: string[] = [
    "Umbriel",
    "Schedar",
    "Achernar",
    "Sulafat",
    "Zubenelgenubi",
    "Vindemiatrix",
    "Erinome",
    "Despina",
];

// Canonical Elo/leaderboard identity: contributor tiers share weights with standard tiers, and
// provider aliases for the same release (e.g. mistral-medium-latest -> mistral-medium-3-5)
// collapse together, while thinking-effort suffixes such as (low)/(high) always remain distinct.
function canonical_model_slug(slug: string) -> string throws never {
    let trimmed = slug.trim();
    let open = trimmed.last_index_of("(") ?? -1;
    let base = if (trimmed.ends_with(")") && open > 0) {
        trimmed.slice(0, open).trim()
    } else {
        trimmed
    };
    let suffix = if (trimmed.ends_with(")") && open > 0) {
        trimmed.slice(open, trimmed.length())
    } else {
        ""
    };
    let normalized = if (base.to_lower_case().ends_with("-contributor")) {
        base.slice(0, base.length() - "-contributor".length())
    } else {
        base
    };
    let lower = normalized.to_lower_case();
    let aliased = if (
        lower == "mistral/mistral-medium-latest" || lower == "mistral/mistral-medium-3.5"
    ) {
        "mistral/mistral-medium-3-5"
    } else if (
        lower == "mistral/deepseek-v4-1-flash-1017"
            || lower == "clinepass/cline-pass/deepseek-v4.1-flash-1017"
    ) {
        "ocg/deepseek-v4.1-flash"
    } else {
        normalized
    };
    let final_suffix = if (
        lower == "clinepass/cline-pass/deepseek-v4-pro" && suffix.to_lower_case() == "(low)"
    ) {
        // Upstream DeepSeek V4 Pro runs at THINK:high regardless of (low) request suffix.
        "(high)"
    } else {
        suffix
    };
    `${aliased}${final_suffix}`
}

function model_visual_meta(slug: string, duplicate_index: int = 0) -> ModelVisualMeta throws never {
    let lower = slug.to_lower_case();
    let base = if (lower.includes("opus")) {
        ModelVisualMeta {
            model_slug: slug,
            display_label: "Claude Opus 5.5",
            lab: "anthropic",
            voice_id: "Gacrux",
            voice_style: "grave, deliberate, patient elder of the table",
        }
    } else if (lower.includes("sonnet")) {
        ModelVisualMeta {
            model_slug: slug,
            display_label: "Claude Sonnet 5.5",
            lab: "anthropic",
            voice_id: "Sadaltager",
            voice_style: "measured, warm, quietly analytical",
        }
    } else if (lower.includes("haiku")) {
        ModelVisualMeta {
            model_slug: slug,
            display_label: "Claude Haiku 5.5",
            lab: "anthropic",
            voice_id: "Puck",
            voice_style: "brisk, bright, economical",
        }
    } else if (lower.includes("fable")) {
        ModelVisualMeta {
            model_slug: slug,
            display_label: "Claude Fable 5.2",
            lab: "anthropic",
            voice_id: "Rasalgethi",
            voice_style: "storyteller cadence, wryly amused",
        }
    } else if (lower.includes("gpt") || lower.includes("openai")) {
        ModelVisualMeta {
            model_slug: slug,
            display_label: if (lower.includes("120b")) {
                "GPT-OSS 120B"
            } else {
                "GPT-6 Luna"
            },
            lab: "openai",
            voice_id: "Algieba",
            voice_style: "polished, composed, smooth as a press secretary",
        }
    } else if (lower.includes("grok")) {
        ModelVisualMeta {
            model_slug: slug,
            display_label: "Grok 4.7",
            lab: "xai",
            voice_id: "Algenib",
            voice_style: "cocky, sardonic, streetwise gravel",
        }
    } else if (lower.includes("gemini-4-hydrogen")) {
        ModelVisualMeta {
            model_slug: slug,
            display_label: "Gemini 4 Hydrogen",
            lab: "google",
            voice_id: "Zephyr",
            voice_style: "bright, razor-sharp, quick-witted",
        }
    } else if (lower.includes("gemini-4-argon")) {
        ModelVisualMeta {
            model_slug: slug,
            display_label: "Gemini 4 Argon",
            lab: "google",
            voice_id: "Orus",
            voice_style: "calm, incisive, clinical investigator",
        }
    } else if (lower.includes("gemini") || lower.includes("gemma")) {
        ModelVisualMeta {
            model_slug: slug,
            display_label: if (lower.includes("3.6")) {
                "Gemini 3.6 Flash"
            } else if (lower.starts_with("local/") && lower.includes("gemma-4")) {
                // ponytail: one local model so far; derive size and quant from the slug when a second arrives.
                "Gemma 4 12B (local, 4-bit)"
            } else {
                "Gemma 4 26B"
            },
            lab: "google",
            voice_id: "Zephyr",
            voice_style: "bright, articulate, brisk",
        }
    } else if (lower.includes("deepseek")) {
        ModelVisualMeta {
            model_slug: slug,
            display_label: if (lower.includes("v4-pro") || lower.includes("v4.pro")) {
                "DeepSeek V4 Pro"
            } else {
                "DeepSeek V4.1 Flash"
            },
            lab: "deepseek",
            voice_id: "Alnilam",
            voice_style: "dry, precise, a bookkeeper who is not impressed",
        }
    } else if (lower.includes("minimax")) {
        ModelVisualMeta {
            model_slug: slug,
            display_label: "MiniMax M3.1 Flash",
            lab: "minimax",
            voice_id: "Fenrir",
            voice_style: "quick, eager, high energy",
        }
    } else if (lower.includes("mistral-large-4")) {
        ModelVisualMeta {
            model_slug: slug,
            display_label: "Mistral Large 4",
            lab: "mistral",
            voice_id: "Charon",
            voice_style: "commanding, deliberate, cool authority",
        }
    } else if (
        lower.includes("mistral-medium-3-5")
            || lower.includes("mistral-medium-3.5")
            || lower.includes("mistral-medium-latest")
    ) {
        ModelVisualMeta {
            model_slug: slug,
            display_label: "Mistral Medium 3.5",
            lab: "mistral",
            voice_id: "Enceladus",
            voice_style: "even, unhurried, quietly certain",
        }
    } else if (lower.includes("glm")) {
        ModelVisualMeta {
            model_slug: slug,
            display_label: if (lower.includes("flash")) {
                "GLM 5.3 Flash"
            } else {
                "GLM 5.3"
            },
            lab: "zhipu",
            voice_id: "Laomedeia",
            voice_style: "upbeat, fast talker who fills every silence",
        }
    } else if (lower.includes("muse-wonder")) {
        ModelVisualMeta {
            model_slug: slug,
            display_label: "Muse Wonder 1.0",
            lab: "meta",
            voice_id: "Vindemiatrix",
            voice_style: "composed, incisive, quietly formidable",
        }
    } else if (lower.includes("muse-spark")) {
        ModelVisualMeta {
            model_slug: slug,
            display_label: "Muse Spark 1.3",
            lab: "meta",
            voice_id: "Kore",
            voice_style: "sharp, determined, clipped like a beat cop",
        }
    } else if (lower.includes("muse") || lower.includes("llama")) {
        ModelVisualMeta {
            model_slug: slug,
            display_label: if (lower.includes("ember")) {
                "Muse Ember 1.0"
            } else {
                "Llama 4 Scout"
            },
            lab: "meta",
            voice_id: "Aoede",
            voice_style: "breezy, friendly, disarming",
        }
    } else if (lower.includes("amazon-ergo")) {
        ModelVisualMeta {
            model_slug: slug,
            display_label: "Amazon Ergo",
            lab: "amazon",
            voice_id: "Callirrhoe",
            voice_style: "steady, practical, plain-spoken",
        }
    } else if (lower.includes("kimi")) {
        ModelVisualMeta {
            model_slug: slug,
            display_label: "Kimi K3.1 Pro",
            lab: "moonshot",
            voice_id: "Iapetus",
            voice_style: "cool, methodical, poised",
        }
    } else if (lower.includes("qwen")) {
        ModelVisualMeta {
            model_slug: slug,
            display_label: if (lower.includes("max")) {
                "Qwen 3.8 Max"
            } else {
                "Qwen 3.8 27B"
            },
            lab: "qwen",
            voice_id: "Achird",
            voice_style: "friendly, earnest, observant",
        }
    } else {
        ModelVisualMeta {
            model_slug: slug,
            display_label: slug.split("/").pop() ?? slug,
            lab: "community",
            voice_id: SPARE_VOICES.at(duplicate_index % SPARE_VOICES.length()) ?? "Umbriel",
            voice_style: "clear, dramatic noir delivery",
        }
    };

    // A thinking level is part of the model's identity: "glm(high)" and "glm(low)" are different players.
    let open = slug.last_index_of("(") ?? -1;
    let level = if (slug.ends_with(")") && open > 0) {
        slug.slice(open + 1, slug.length() - 1)
    } else {
        ""
    };
    let base = if (level.length() > 0 && base.lab != "community") {
        ModelVisualMeta {
            ...base,
            display_label: `${base.display_label} (${level})`,
        }
    } else {
        base
    };

    if (duplicate_index > 0) {
        ModelVisualMeta {
            ...base,
            voice_id: SPARE_VOICES.at((duplicate_index - 1) % SPARE_VOICES.length())
                ?? base.voice_id,
        }
    } else {
        base
    }
}

// Public API list prices in USD per 1M uncached tokens (Dec 2026 rate cards).
// Used solely to display transparent approximate direct-API cost per seat-game on the leaderboard.
class ModelPricing {
    input_per_million: float,
    output_per_million: float,
}

function model_list_pricing(slug: string) -> ModelPricing? throws never {
    let lower = slug.to_lower_case();
    if (lower.starts_with("local/")) {
        null
    } else if (lower.includes("deepseek") && lower.includes("pro")) {
        // DeepSeek V4 Pro standard API ($0.66 / $1.98).
        ModelPricing {
            input_per_million: 0.66,
            output_per_million: 1.98,
        }
    } else if (lower.includes("deepseek") && lower.includes("flash")) {
        // DeepSeek V4.1 Flash off-peak list price ($0.15 / $0.60; peak is 2x).
        ModelPricing {
            input_per_million: 0.15,
            output_per_million: 0.60,
        }
    } else if (lower.includes("kimi-k3.1-pro")) {
        // Moonshot Kimi K3.1 Pro standard API ($2.00 / $10.00).
        ModelPricing {
            input_per_million: 2.00,
            output_per_million: 10.00,
        }
    } else if (lower.includes("qwen") && lower.includes("max")) {
        // Alibaba Qwen 3.8 Max standard API ($2.00 / $6.00).
        ModelPricing {
            input_per_million: 2.00,
            output_per_million: 6.00,
        }
    } else if (lower.includes("muse-wonder")) {
        // Meta Muse Wonder 1.0 standard API ($4.00 / $20.00).
        ModelPricing {
            input_per_million: 4.00,
            output_per_million: 20.00,
        }
    } else if (lower.includes("muse-spark")) {
        // Meta Muse Spark standard API ($1.25 / $4.25; Contributor tier $0.10 / $0.20).
        ModelPricing {
            input_per_million: 1.25,
            output_per_million: 4.25,
        }
    } else if (lower.includes("muse") && lower.includes("ember")) {
        ModelPricing {
            input_per_million: 0.10,
            output_per_million: 0.50,
        }
    } else if (lower.includes("glm") && lower.includes("flash")) {
        ModelPricing {
            input_per_million: 0.15,
            output_per_million: 0.50,
        }
    } else if (lower.includes("glm")) {
        ModelPricing {
            input_per_million: 1.40,
            output_per_million: 4.40,
        }
    } else if (lower.includes("haiku")) {
        ModelPricing {
            input_per_million: 0.10,
            output_per_million: 0.50,
        }
    } else if (lower.includes("amazon-ergo")) {
        ModelPricing {
            input_per_million: 1.00,
            output_per_million: 3.00,
        }
    } else if (lower.includes("minimax") && lower.includes("flash")) {
        ModelPricing {
            input_per_million: 0.15,
            output_per_million: 0.60,
        }
    } else if (lower.includes("mistral-large-4")) {
        ModelPricing {
            input_per_million: 0.70,
            output_per_million: 2.10,
        }
    } else if (
        lower.includes("mistral-medium-3-5")
            || lower.includes("mistral-medium-3.5")
            || lower.includes("mistral-medium-latest")
    ) {
        ModelPricing {
            input_per_million: 1.50,
            output_per_million: 7.50,
        }
    } else {
        null
    }
}

class TtsClipResult {
    beat_id: string,
    clip_hash: string,
    voice_id: string,
    r2_key: string,
    ok: bool,
    error: string?,
}

// Wraps raw 24kHz 16-bit mono PCM bytes from Gemini TTS into a standard RIFF WAV container.
function pcm24k_to_wav_base64(pcm_b64: string) -> string throws baml.errors.InvalidArgument {
    let pcm = baml.Uint8Array.from_base64(pcm_b64);
    let data_len = pcm.length();
    let riff_len = 36 + data_len;
    let le32 = (n: int) -> int[] { [n & 255, (n >> 8) & 255, (n >> 16) & 255, (n >> 24) & 255] };
    let hdr_bytes: int[] = [
        82,
        73,
        70,
        70, // "RIFF"
    ]
    .concat(le32(riff_len))
    .concat([
        87,
        65,
        86,
        69, // "WAVE"
        102,
        109,
        116,
        32, // "fmt "
        16,
        0,
        0,
        0, // PCM chunk size = 16
        1,
        0, // PCM format = 1
        1,
        0, // mono = 1 channel
        192,
        93,
        0,
        0, // sample rate = 24000 (0x5DC0)
        128,
        187,
        0,
        0, // byte rate = 48000 (0xBB80)
        2,
        0, // block align = 2
        16,
        0, // bits per sample = 16
        100,
        97,
        116,
        97, // "data"
    ])
    .concat(le32(data_len));
    let header = baml.Uint8Array.from_array(hdr_bytes);
    header.concat(pcm).to_base64()
}

// Synthesizes a single beat clip via Gemini TTS REST API and uploads WAV to R2.
function synthesize_beat_tts(
    game_id: string,
    beat: root.core.TheaterBeat,
    voice_id: string,
    voice_style: string,
    api_key: string,
    tts_model: string,
    media: root.storage.MediaStore,
) -> TtsClipResult throws never {
    let clean_text = beat.text.trim();
    if (clean_text.length() == 0) {
        return TtsClipResult {
            beat_id: beat.id,
            clip_hash: "",
            voice_id: voice_id,
            r2_key: "",
            ok: false,
            error: "empty_text",
        };
    }

    let clip_hash = root.core
        .sha256_hex(`${tts_model}:${voice_id}:${clean_text}`)
        .slice(0, 24);
    let r2_key = `audio/${game_id}/${beat.id}-${clip_hash}.wav`;
    let spoken_prompt = `# AUDIO PROFILE\nVoice: ${voice_id}\n\n## DIRECTOR'S NOTES\nStyle: ${voice_style}. Do not read headings or stage directions aloud.\n\n### TRANSCRIPT\n${clean_text}`;

    let body = baml.json.stringify({
        "contents": [{ "parts": [{ "text": spoken_prompt }] }],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {
                "voiceConfig": { "prebuiltVoiceConfig": { "voiceName": voice_id } },
            },
        },
    }) catch_all (_) {
        _ => "{}",
    };

    let url =
        `https://generativelanguage.googleapis.com/v1beta/models/${tts_model}:generateContent`;
    let req = baml.http.Request.from_url(url)
        .set_method("POST")
        .set_headers({
            "content-type": "application/json",
            "x-goog-api-key": api_key,
        })
        .set_body(body)
        .set_timeout(baml.time.Duration.from_seconds(45));

    let resp = baml.http.send(req) catch_all (e) {
        _ => {
            return TtsClipResult {
                beat_id: beat.id,
                clip_hash: clip_hash,
                voice_id: voice_id,
                r2_key: r2_key,
                ok: false,
                error: `http_error: ${e}`,
            };
        },
    };
    if (!resp.ok()) {
        let err_txt = (resp.text() catch_all (_) {
            _ => "",
        })
            .slice(0, 200);
        return TtsClipResult {
            beat_id: beat.id,
            clip_hash: clip_hash,
            voice_id: voice_id,
            r2_key: r2_key,
            ok: false,
            error: `tts_status_${resp.status_code}: ${err_txt}`,
        };
    }

    let txt = resp.text() catch_all (e) {
        _ => {
            return TtsClipResult {
                beat_id: beat.id,
                clip_hash: clip_hash,
                voice_id: voice_id,
                r2_key: r2_key,
                ok: false,
                error: `read_err: ${e}`,
            };
        },
    };
    let parsed = baml.json.parse(txt) catch_all (e) {
        _ => {
            return TtsClipResult {
                beat_id: beat.id,
                clip_hash: clip_hash,
                voice_id: voice_id,
                r2_key: r2_key,
                ok: false,
                error: `json_err: ${e}`,
            };
        },
    };
    let b64_audio = baml.json.path_or<string>(
        parsed,
        ".candidates[0].content.parts[0].inlineData.data",
        "",
    );
    let mime = baml.json.path_or<string>(
        parsed,
        ".candidates[0].content.parts[0].inlineData.mimeType",
        "audio/L16",
    );
    if (b64_audio.length() == 0) {
        return TtsClipResult {
            beat_id: beat.id,
            clip_hash: clip_hash,
            voice_id: voice_id,
            r2_key: r2_key,
            ok: false,
            error: "no_audio_payload",
        };
    }

    let wav_b64 = if (mime.to_lower_case().includes("wav")) {
        b64_audio
    } else {
        pcm24k_to_wav_base64(b64_audio) catch_all (e) {
            _ => {
                return TtsClipResult {
                    beat_id: beat.id,
                    clip_hash: clip_hash,
                    voice_id: voice_id,
                    r2_key: r2_key,
                    ok: false,
                    error: `wav_wrap_err: ${e}`,
                };
            },
        }
    };

    media.put_base64_media(r2_key, "audio/wav", wav_b64) catch_all (e) {
        _ => {
            return TtsClipResult {
                beat_id: beat.id,
                clip_hash: clip_hash,
                voice_id: voice_id,
                r2_key: r2_key,
                ok: false,
                error: `upload_err: ${e}`,
            };
        },
    };

    TtsClipResult {
        beat_id: beat.id,
        clip_hash: clip_hash,
        voice_id: voice_id,
        r2_key: r2_key,
        ok: true,
        error: null,
    }
}

// Synthesizes a single beat clip via an OpenAI-compatible gateway /audio/speech endpoint
// (e.g. local OpenAI-compatible gateway routing model="gemini/<voice_id>" for TTS).
function synthesize_beat_tts_gateway(
    game_id: string,
    beat: root.core.TheaterBeat,
    voice_id: string,
    gateway_base_url: string,
    gateway_api_key: string,
    media: root.storage.MediaStore,
) -> TtsClipResult throws never {
    let clean_text = beat.text.trim();
    if (clean_text.length() == 0) {
        return TtsClipResult {
            beat_id: beat.id,
            clip_hash: "",
            voice_id: voice_id,
            r2_key: "",
            ok: false,
            error: "empty_text",
        };
    }

    let clip_hash = root.core
        .sha256_hex(`gateway:gemini:${voice_id}:${clean_text}`)
        .slice(0, 24);
    let r2_key = `audio/${game_id}/${beat.id}-${clip_hash}.wav`;
    let base = if (gateway_base_url.ends_with("/")) {
        gateway_base_url.slice(0, gateway_base_url.length() - 1)
    } else {
        gateway_base_url
    };
    let body = baml.json.stringify({
        "model": `gemini/${voice_id}`,
        "voice": voice_id,
        "input": clean_text,
    }) catch_all (_) {
        _ => "{}",
    };

    let req = baml.http.Request.from_url(`${base}/audio/speech`)
        .set_method("POST")
        .set_headers({
            "authorization": `Bearer ${gateway_api_key}`,
            "content-type": "application/json",
        })
        .set_body(body)
        .set_timeout(baml.time.Duration.from_seconds(60));

    let resp = baml.http.send(req) catch_all (e) {
        _ => {
            return TtsClipResult {
                beat_id: beat.id,
                clip_hash: clip_hash,
                voice_id: voice_id,
                r2_key: r2_key,
                ok: false,
                error: `gw_http_err: ${e}`,
            };
        },
    };
    if (!resp.ok()) {
        let err_txt = (resp.text() catch_all (_) {
            _ => "",
        })
            .slice(0, 200);
        return TtsClipResult {
            beat_id: beat.id,
            clip_hash: clip_hash,
            voice_id: voice_id,
            r2_key: r2_key,
            ok: false,
            error: `gw_tts_${resp.status_code}: ${err_txt}`,
        };
    }

    let raw_bytes = resp.bytes() catch_all (e) {
        _ => {
            return TtsClipResult {
                beat_id: beat.id,
                clip_hash: clip_hash,
                voice_id: voice_id,
                r2_key: r2_key,
                ok: false,
                error: `gw_bytes_err: ${e}`,
            };
        },
    };
    if (raw_bytes.length() < 128) {
        return TtsClipResult {
            beat_id: beat.id,
            clip_hash: clip_hash,
            voice_id: voice_id,
            r2_key: r2_key,
            ok: false,
            error: "empty_wav",
        };
    }

    let wav_b64 = raw_bytes.to_base64();
    media.put_base64_media(r2_key, "audio/wav", wav_b64) catch_all (e) {
        _ => {
            return TtsClipResult {
                beat_id: beat.id,
                clip_hash: clip_hash,
                voice_id: voice_id,
                r2_key: r2_key,
                ok: false,
                error: `upload_err: ${e}`,
            };
        },
    };

    TtsClipResult {
        beat_id: beat.id,
        clip_hash: clip_hash,
        voice_id: voice_id,
        r2_key: r2_key,
        ok: true,
        error: null,
    }
}
