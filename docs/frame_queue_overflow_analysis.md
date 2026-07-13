# Frame queue overflow / "frame processing too slow" — 原因究明と対策

```
last_updated: 2026-07-09
status:       根本原因ほぼ確定（display = MATLAB main-thread per-frame 処理律速）。
              次回 rig で (a) 恒久ノブ特定 (b) 定量 (c) resonant 可否 を詰める。
related:      status.md / in_vivo_migration_runsheet.md / sync_architecture.md
scope:        なぜ余裕あるPCで低負荷でも警告/overflow が出るか、の理屈と対処。
```

---

## 0. 結論（先に）

**`Frame processing may be too slow to keep up with acquisition` と `Frame queue overflow`
は、disk 帯域でも CPU/RAM でもなく、MATLAB シングルスレッドの per-frame 処理レートが
律速。主犯は live display の描画。取得中に display を切る/間引くのが解。**

- 実証済: 取得中 `hSI.hChannels.channelDisplay = []`（描画 off・`channelSave` は不変で
  4ch 記録維持）で **overflow は消滅**（警告のみ残・frame 喪失なし）。
- resonant は「速いから無理」ではない。天井は scan 速度でなく MATLAB per-frame 処理。
  描画を切れば/間引けば resonant の frame 頻度でも通せる見込み。

---

## 1. なぜ余裕あるPCで低負荷でも出るのか（機序）

### 1.1 frame queue は 2 段構造
ScanImage の acquisition は frame queue が二段（ソース: `@Acquisition`）:
- **frame logger queue** — disk 書き込み用。C++/mex 側。NVMe なら GB/s 級で余裕。
- **matlab frame queue** — MATLAB で処理する用。上限 `FRAME_QUEUE_MATLAB_SIZE_LIMIT_MB = 250`。

`Frame processing may be too slow` は **matlab frame queue 側**が捌けていない警告。
disk（logger queue）ではない。

### 1.2 MATLAB はシングルスレッド
MATLAB main thread が、frame ごとに順番に:
- **display 描画**（scene graph 更新・contrast・histogram） ← 最重量
- averaging / ROI 処理 / queue 管理
- （frameAcquired User Function があればそれも。本系は空＝無害）

を実行。frame period（13.29Hz なら **75 ms**）以内に終わらないと queue に溜まる。
溜まりかけ = 警告、250 MB 超 = overflow。

**→ 律速は「MB/s」ではなく「秒あたり何 frame を MATLAB 関数で捌けるか」。**
だから 1.7 MB/s（128²×4ch×2byte×13.29Hz）という disk には無意味な低負荷でも、
per-frame の MATLAB 処理が重ければ天井に当たる。PC の生スペックは効かない
（シングルスレッドの壁）。

### 1.3 「window を触ると落ちる」が動かぬ証拠
UI イベント（マウス/ドラッグ/リサイズ）も同じ main thread event queue に載る。
触ると frame drain が割り込まれて stall → overflow。これは描画/UI が main thread を
食っている直接証拠。`SceneTree: Could not find node in replaceChild` 大量発生も、
描画エンジンが per-frame に追われて破綻している症状。

### 1.4 公式の裏付け
- Changelog: 「Optimize frame acquired callbacks to eliminate **display and processing
  lag**」= Vidrio 自身が「display が frame 処理を遅らせる」ことを認識し最適化を入れている。
  → 本系で観測した「描画が主犯」は公式認識と一致。
- これは **バグでなく MATLAB の構造的制約**なので、公式 doc に「トラブル」として単独項では
  載らない。代わりに回避策が設計として散在（下記 §3）。

---

## 2. 切り分けの記録（何がシロで何がクロか）

| 容疑 | 判定 | 根拠 |
|---|---|---|
| disk speed | **シロ** | logging path D: = WD Blue SN5100（NVMe/SSD）。C: も SN850X(NVMe)。1.7MB/s で溢れるので帯域無関係。 |
| injector (DoTask arm) | **シロ** | arm を外しても再現。N/cycle/buffer サイズは無関係。 |
| syncControlPanel timer | **シロ** | panel を閉じても再現。 |
| Data Recorder Time Plot | **シロ** | 非表示（View 押さず）でも再現。 |
| tif/h5 同一ディレクトリ | **シロ** | 別フォルダ/同一フォルダで結果が変わらない（当初クロと誤認 → 対照で否定）。 |
| データ量（pixel/bin/ch） | **副次** | pixel/bin より **frame 頻度**が支配。bin↑/scan↓（=頻度↓）で消える。 |
| **live display 描画** | **クロ（主犯）** | `channelDisplay=[]` で overflow 消滅。window 接触で誘発。SceneTree エラー随伴。公式 changelog と一致。 |

※ overflow は消えても **警告は残る**（描画 off でも 13.29Hz で per-frame 処理が際）。
= 天井が低め。描画は最大要因だが唯一ではなく、per-frame 処理全体が縁にある。

---

## 3. 対策（効果順・他ラボ標準と同じ）

### 3.1 取得中 display を切る（実証済・最優先）
```matlab
hSI.hChannels.channelDisplay = [];     % 描画 off（save は channelSave で維持）
% 戻す: hSI.hChannels.channelDisplay = 1;  % 1ch だけ表示
```
本番が「撮って後で解析」なら live 画像は不要。overflow が確実に消える。

### 3.2 表示 ch を 1 枚に（live を見たい折衷）
`channelDisplay = 1` で描画 1 枚（4→1 で描画負荷 1/4）。overflow せず警告も減るか要確認。

### 3.3 display 間引きノブ（次回 rig で名称特定）
SI4 には `frameAcqFcnDecimationFactor`（N frame に 1 回だけ MATLAB 処理）が存在。
SI2026 では `hSI.hDisplay` に無い（`properties(hSI.hDisplay)` で不在確認済）。
→ **移動/改名先を次回特定**。探索候補:
```matlab
properties(hSI)                 % 直下
properties(hSI.hScan2D)         % scan2d 側
% grep 候補名: *Decimation* / *FrameBatch* / *displayRate* / stripingMaxRate
```
`hSI.hDisplay.renderer` の値も確認（SceneTree エラーが renderer 由来か。軽い renderer に
できれば描画コスト減）。

### 3.4 FOCUS/GRAB の使い分け
FOCUS は saving/triggering/volume/MROI を無効化する軽量モード（公式）。探索は FOCUS、
本番 GRAB では最小表示。

### 3.5 save ch を最小化
radial front に不要な PMT ch があれば `channelSave` から外す。per-frame 書き込み減。

---

## 4. 次回 rig 診断プラン（定量 + 恒久ノブ + resonant）

### G-A: 天井の定量（frame 頻度 vs データ量の確定）
1. `channelDisplay=[]`（描画 off）で **13.29Hz×128²×4ch を完走させる**
   → 完走すれば「描画 off で実用可」を確定（警告は許容・frame 喪失なしを確認）。
2. **256×256×4ch を frame rate 13.29Hz 固定**（pixel 4倍・頻度同じ）で描画 off:
   - 落ちない → **frame 頻度が天井**（データ量無関係）を確定。
   - 悪化 → データ量も効く。
3. 描画 **on** に戻し、frame rate を段階的に上げ、**警告が出始める Hz** を記録（描画 on の天井）。
   同じことを描画 **off** でも測り、**描画 on/off で天井 Hz がどれだけ上がるか**を数値化。

→ 「描画 off で何 Hz まで行けるか」が出れば、resonant / 高速 raster の可否が定量で言える。

### G-B: 恒久間引きノブの特定（§3.3）
`properties(hSI)` / `properties(hSI.hScan2D)` から decimation/batch/displayRate 系を探す。
見つかれば「描画は残しつつ N 分の 1 に間引いて overflow 回避」が可能 = live を見ながら撮れる。

### G-C: resonant 可否テスト
描画 off 前提で resonant を選択し、狙いの frame 頻度で overflow せず回るか。
- 512 line 相当（~15-30Hz）: galvo と同水準の頻度 → 通る見込み。
- 高 fps（低 line 数）: 頻度が上がる → 描画 off + save ch 最小化が要る可能性。
- resonant は striping display（`stripingMaxRate`）で表示自体が間引かれる利点あり。

### G-D: User Function ロード確認（別件・要注意）
本日 `hSI.hUserFunctions.userFunctionsCfg` が **acqModeArmed 空 1 件のみ**だった。
`user_function_ts_20260608.json`（acqModeStart→syncArmStart / acqAbort・acqDone→syncDisarm
の 3 件）と**不一致**。injector が UF 自動 arm でなく GUI 手動 arm で回っていた可能性。
→ 次回 preflight で UF セットが json どおりロードされているか確認（runsheet G3 と整合）。

---

## 5. status.md / runsheet 追記案

### status.md「既知の注意」
> **frame queue overflow = live display の MATLAB main-thread per-frame 処理律速
> （2026-07-09 特定）**: frame queue は 2 段（logger=disk/GB級・matlab=250MB上限）。
> 警告/overflow は **matlab 側**＝MATLAB シングルスレッドの per-frame 処理（主に描画）が
> frame period 内に終わらないため。**PC 生スペック無関係**（シングルスレッドの壁）。
> **対策=取得中 `hSI.hChannels.channelDisplay=[]`（描画 off・save 維持）**で overflow 消滅
> （警告は残るが frame 喪失なし）。window 操作で誘発・`SceneTree...replaceChild` 随伴。
> 対照棄却: disk(C/D とも NVMe)/injector/panel timer/Time Plot/同一フォルダ/データ量。
> 公式 changelog「frame acquired callback 最適化で display lag 解消」と一致。
> resonant は不可ではない（天井は scan 速度でなく per-frame 処理）。

### 改訂履歴
> | 2026-07-09 | **frame queue overflow 根因＝MATLAB main-thread per-frame 処理律速（主犯 display 描画）を特定**。`channelDisplay=[]` で overflow 消滅。2 段 queue 構造（matlab 250MB 上限）をソースで確認。disk/injector/panel/TimePlot/同一フォルダ/データ量は対照で棄却。別件: userFunctionsCfg が実機で acqModeArmed 空 1 件のみ（json 3 件と不一致）＝次回 UF ロード要確認。 |

### runsheet（preflight に新項）
> - [ ] **取得中 `hSI.hChannels.channelDisplay = []`**（描画 off）。live display 有効だと
>       MATLAB per-frame 処理が律速して frame queue overflow（2026-07-09）。save は
>       `channelSave` で 4ch 維持。live 確認は FOCUS/idle 時のみ。
> - [ ] （resonant/高fps 時）save ch を最小化・描画 off を徹底。

### runsheet abort 表
> | frame queue overflow / frame processing too slow | live display の MATLAB per-frame 処理律速 | `channelDisplay=[]`（描画 off）・window 非接触・save ch 最小化 |
