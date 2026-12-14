// 녹화 영상(demo/out/**/video.webm) → docs/demo.gif (ffmpeg 두 번: 팔레트 만들기 → 팔레트로 GIF)
// 크기 목표 5MB 이하: 폭 960px, 초당 8장, 색 128개. 넘으면 폭·장 수를 줄여 다시 만든다.
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const OUT = path.resolve(HERE, "..", "..", "docs", "demo.gif");
const FFMPEG = process.env.FFMPEG ?? (fs.existsSync("/opt/homebrew/bin/ffmpeg") ? "/opt/homebrew/bin/ffmpeg" : "ffmpeg");
const LIMIT = 5 * 1024 * 1024;

function findVideo(dir) {
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    const p = path.join(dir, e.name);
    if (e.isDirectory()) {
      const v = findVideo(p);
      if (v) return v;
    } else if (e.name.endsWith(".webm")) return p;
  }
  return null;
}

const video = findVideo(path.join(HERE, "out"));
if (!video) throw new Error("demo/out 에 녹화 영상이 없습니다. 먼저 녹화하세요 (npm run demo:record).");

const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "rebal-demo-"));
const palette = path.join(tmp, "palette.png");
try {
  for (const [width, fps, colors] of [[960, 8, 128], [880, 7, 96], [800, 6, 64]]) {
    const f = `fps=${fps},scale=${width}:-1:flags=lanczos`;
    execFileSync(FFMPEG, ["-y", "-loglevel", "error", "-i", video, "-vf", `${f},palettegen=max_colors=${colors}:stats_mode=diff`, palette]);
    execFileSync(FFMPEG, ["-y", "-loglevel", "error", "-i", video, "-i", palette,
      "-lavfi", `${f}[x];[x][1:v]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle`, "-loop", "0", OUT]);
    const size = fs.statSync(OUT).size;
    console.log(`${path.relative(process.cwd(), OUT)}: ${(size / 1024 / 1024).toFixed(2)}MB (폭 ${width}, ${fps}fps, ${colors}색)`);
    if (size <= LIMIT) break;
  }
} finally {
  fs.rmSync(tmp, { recursive: true, force: true });
}
