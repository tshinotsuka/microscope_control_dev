# Frame queue overflow / "frame processing too slow" — 原因究明と対策

```
last_updated: 2026-07-13
status:       RESOLVED（実機で 4ch / 16.7Hz / 20000frame クリーン完走）。
              解＝viewport は残す ＋ live histogram を別ウィンドウに分離。
              ※ 07-09 版の結論（channelDisplay=[] で解決）は誤り。本版で全面訂正。
related:      status.md / in_vivo_migration_runsheet.md / NEXT_SESSION_kickoff.md
scope:        「推奨スペックPCなのに低負荷で警告/overflow」の機序と、実機で確定した運用解。
```

---

## 0. 結論（先に）

**真因＝MATLAB main-thread の per-frame 処理が frame period に間に合わないこと。**
コストの主体は **(a) live histogram の per-frame 更新** と **(b) 表示 ch 数ぶんの描画**。
disk・データ帯域・CPU/RAM は無関係（**2.2 MB/s で溢れる**＝帯域の問題ではない）。

### 確定した運用解（実機 PASS・2026-07-13）

| 項目 | 設定 |
|---|---|
| ch | **save 4ch・display 4ch**（両者は連動し分離不可・§2.2） |
| frame rate | **16.7 Hz** |
| 長さ | **20000 frame** |
| viewport | **残す**（消すな＝§2.3 の罠） |
| live histogram | **別ウィンドウに分離**（← 決め手） |
| grab 中 | **window に触らない・設定を変えない** |

→ **クリーン完走。** 警告（`Frame processing may be too slow`）は出るが
**overflow なし＝frame 喪失なし**（警告と overflow は別物）。

### 実測の対比

| 条件 | 結果 |
|---|---|
| 4ch・histogram 分離なし | **12000 frame で overflow** |
| 4ch・**histogram 別ウィンドウ** | **20000 frame 完走** ✅ |
| 1ch（save も display も 1） | 20000 完走（ただし記録 1ch＝本番要件を満たさない） |
| viewport を消す | **数 frame で overflow**（毎フレーム例外・§2.3） |

---

## 1. 機序：なぜ「余裕あるPC」で「低負荷」でも出るのか

### 1.1 律速は帯域でなく per-frame の MATLAB 処理レート
ScanImage の frame queue は **logger 側（disk 書き込み・C++/mex）** と **MATLAB 処理側**に分かれ、
本警告は **MATLAB 側**が捌けていないときに出る。MATLAB は **シングルスレッド**で、
frame ごとに順番に処理する。

16.7 Hz なら **1 frame = 約 60 ms**。この中で per-frame 処理が終わらなければ queue に溜まり、
溜まりかけ＝**警告**、溢れ＝**overflow**。

**→ 律速は「MB/s」ではなく「秒あたり何 frame を MATLAB 関数で捌けるか」。**
128²×4ch×2byte×16.7Hz ≒ **2.2 MB/s** は NVMe には無意味な低負荷。だから
**PC の生スペック（CPU コア数・RAM・NVMe）を上げても天井は上がらない**（シングルスレッドの壁）。
公式 PC 要件（logging drive >300 MB/s）は **logger 側**の話で、本件とはレイヤが違う。

### 1.2 per-frame チェーン（実機のスタックトレースで確認）
```
frameAcquired
 → RggScan.frameAcquiredFcn
   → SI.zzzFrameAcquiredFcn
     → DataManager.stripeAcquired
        → notify('HistogramDataUpdated') → HistogramsGui.updateHistograms   ← (a) histogram
        → display 更新（scene graph / SceneTree）                            ← (b) 描画・ch 数に比例
```
**(a) と (b) が per-frame コストの主体。** どちらも GUI 側の処理で、ch 数に応じて重くなる。
`frameAcquired` User Function は空（設計どおり）＝無害。

### 1.3 公式の裏付け
Changelog に「Optimize frame acquired callbacks to eliminate **display and processing lag**」
＝Vidrio 自身が「display 系が frame 処理を遅らせる」と認識して最適化を入れている。
**バグではなく MATLAB の構造的制約**なので、公式 doc に単独のトラブル項としては載らない。
他ラボも「出ない」のではなく、**display を軽くして運用している**のが実態。

---

## 2. 実機で判明した仕様・罠（最重要）

### 2.1 `channelDisplay` は console から set できない（GUI が唯一の経路）
```matlab
hSI.hChannels.channelDisplay = [];   % → 無視される（エラーも出ない）
hSI.hChannels.channelDisplay = 1;    % → 無視される
hSI.hChannels.channelDisplay         % → 1 2 3 4 のまま
```
**エラーを出さずに黙って捨てられる。** GUI（CHANNELS ウィンドウ）で操作したときのみ反映。
→ **set したら必ず読み返して検証する。**

> **07-09 版の「`channelDisplay=[] `で overflow 消滅」は、この読み返しを怠った誤結論。**
> あの時点で描画は一切減っていなかった。以後、`ans` を確認せずに結論を出さない。

### 2.2 `channelSave` と `channelDisplay` は連動する（分離不可）
```matlab
% GUI で display=1ch にした状態から
hSI.hChannels.channelSave = [1 2 3 4];
hSI.hChannels.channelSave      % 1 2 3 4
hSI.hChannels.channelDisplay   % 1 2 3 4  ← 1 のはずが引きずられて 4ch に戻る
```
**「save 4ch × display 1ch」は作れない**（GUI でも property でも）。
→ 「記録は 4ch のまま描画だけ減らす」という逃げ道は**存在しない**。
→ だから **histogram 側を削る**のが唯一の実効策になった。

### 2.3 【罠】viewport を消してはいけない
viewport（Channel Display 窓）を消すと `HistogramsGui.updateHistograms` が
```
zMask = obj.hSIGui.hSelectedViewport.currentZ == hRoiData.zs;
→ 入力引数が不足しています（hSelectedViewport が空）
```
で **frame ごとに例外を投げる**。MATLAB の例外処理は極めて重く、
**per-frame 例外 × 16.7 Hz → frame drain 崩壊 → 即 overflow**。

**「負荷を減らそうとして viewport を消す」は逆効果。**
過去の矛盾（「ch を 4→1 に減らしたら数枚で止まった」）はこれが原因＝負荷を減らしたのではなく
**毎フレーム例外を撒いていた**。
**viewport は正常に存在させたまま、histogram を別ウィンドウにする**のが正しい。

### 2.4 既に最適化済み＝これ以上削れないもの
| property | 値 | 備考 |
|---|---|---|
| `bidirectional` | **true** | 既に双方向（galvo 側レバー使用済み） |
| `pixelBinFactor` | **8** | 既に高め |
| `recordScannerFeedback` | **false** | raster では OFF（正しい） |
| `logFramesPerFile` | **Inf** | per-frame の file open/close なし（正しい） |
| `stripingEnable` | **false** | striping は既に無効 |
| `renderer` | `'auto'` | 未検証（余地はあるかも） |

→ **galvo 側・logging 側に削り代はほぼ無い。天井を決めているのは GUI の per-frame 処理。**

---

## 3. 切り分けの記録（対照で棄却した容疑）

| 容疑 | 判定 | 根拠 |
|---|---|---|
| disk speed | **シロ** | D: = WD Blue SN5100（NVMe）、C: = SN850X（NVMe）。2.2 MB/s で溢れる＝帯域無関係。 |
| tif/h5 同一ディレクトリ | **シロ** | 対照で否定（一度クロと誤認 → 撤回）。 |
| injector（DoTask arm） | **シロ** | arm を外しても再現。N/cycle/buffer サイズ無関係。 |
| syncControlPanel timer | **シロ** | panel を閉じても再現。 |
| Data Recorder Time Plot | **シロ** | 非表示でも再現。 |
| データ量（pixel/bin） | **副次** | 帯域でなく per-frame 処理時間として効く。 |
| **live histogram の per-frame 更新** | **クロ（主因）** | 別ウィンドウ化で 12000 → 20000 完走。 |
| **表示 ch 数ぶんの描画** | **クロ（主因）** | 1ch なら余裕・4ch で天井際。 |
| **viewport を消す** | **禁じ手** | 毎フレーム例外 → 即 overflow（§2.3）。 |

---

## 4. 運用 SOP（preflight に入れる）

1. **SI 再起動直後に UF を投入**（永続化されない・§5）。
2. **viewport は残す**（消さない）。
3. **live histogram を別ウィンドウに分離する**。
4. **grab 中は window に触らない・設定を変えない**（UI イベントが main thread に割り込む）。
5. property を変えたら **必ず読み返して検証**（`channelDisplay` は黙って無視される）。
6. **警告と overflow を区別する**
   - `Frame processing may be too slow` のみ → **frame 喪失なし・続行可**
   - `Frame queue overflow` → **frame を失っている・そのデータは破棄**

---

## 5. User Function は永続化されない（重要・別件）

`hSI.hUserFunctions.userFunctionsCfg` は **SI 再起動のたびに消える**（永続化しない方針）。
消えた状態で grab すると **injector が自動 arm されず、警告もなく撃たれないまま撮り切る**
（過去に実際に発生）。**毎起動で投入し、必ず検証する。**

```matlab
hSI.hUserFunctions.userFunctionsCfg = struct( ...
  'EventName',   {'acqModeStart','acqAbort','acqDone'}, ...
  'UserFcnName', {'syncArmStart','syncDisarm','syncDisarm'}, ...
  'Arguments',   {{},{},{}}, ...
  'Enable',      {true,true,true});
struct2table(hSI.hUserFunctions.userFunctionsCfg)   % 3件・Enable=true を目視確認
```

---

## 6. 残件（次回以降）

- **警告そのものの解消**（現状 overflow はしないが天井際＝余裕ゼロ）
  - `renderer` を `'auto'` から軽いものへ変えられるか
  - histogram を**完全に閉じる**手段の有無（現状「別ウィンドウ化」が到達点）
  - **MROI** で per-frame の pixel 数を削る（radial front なら血管周囲のみ＝科学的にも合理的・最有望）
- **天井の定量**: 現設定（4ch・histogram 分離）で **何 Hz まで完走するか**。16.7 Hz は PASS、20/25 Hz は未測。
- **resonant 可否**: 天井は scan 速度でなく per-frame 処理なので「resonant だから不可」とは言えない。
  ただし **未検証**（resonant の frame 頻度で per-frame 処理が間に合うかは実測が要る）。
- **`channelSave`/`channelDisplay` の連動を外す方法**があるか（あれば描画だけ削れて大幅に楽になる）。
