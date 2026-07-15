# NEXT SESSION kickoff — 取得側（次回）

```
last_updated:   2026-07-14

priority_truth: in_vivo_water_imaging_brain/docs/strategy_roadmap.md（優先順位の単一の正）

reflects:       status.md（取得側 bench 正本）/ roadmap

scope:          次セッションの頭出し。状態の正本＝status.md / roadmap。本 doc は「次に何を・どの順で・なぜ」だけ。
```

> 起動時: 古い kickoff を current 扱いしない。`last_updated` を確認。状態は status.md / roadmap が正。

---

## 0. いまの地点（1 段落）

**(A) engineering ゲート完全クローズ ＋ C5（frame queue overflow）closed。** 06-23 に C1（pixel size・両対物 graticule）を確定して (A) を閉じ、07-13 に**高速 raster の実用ブロッカー C5 を解消**（**4ch・16.7Hz・20000frame クリーン完走**）。root cause は **MATLAB main-thread の per-frame 処理律速**（主体＝**live histogram の per-frame 更新**＋**表示 ch 数ぶんの描画**）で、**disk/帯域/PC スペックは無関係**。解＝**viewport は残す ＋ live histogram を別ウィンドウに分離**。あわせて **UF が SI 再起動で消える**（永続化しない）ことが判明＝**毎起動で投入＋検証が必須**。**次は in-vivo シェイクダウン（runsheet）へ。**

---

## 0.5 ゲートの正直な見取り図（A/B/C・scope creep 防止）

> systemic-water pivot（roadmap §0.5）の feasibility（science）ゲートは未検証。engineering の達成感で awake 未検証のまま不可逆取得に走らない。3 バケツを分離維持。

- **(A) engineering ゲート ＝ 完全クローズ**（C1 + ①②R1C2C3C4 + **C5**）。契約全開。
- **(B) 動物不要・可逆 de-risk** ＝ figure を metadata 由来へ（A-4）／QC guard（objRes!=15・対物期待値突合）／behavior の mains 接地対策／ALS CNR phantom／overlay 実データ。
- **(C) systemic-D2O 不可逆前ゲート** ＝ awake/vasomotion-intact・plasma tracer ref・vessel-type ID・fast-SRS feasibility。**(A) に溶かさない。in-vivo シェイクダウンはこの (C) を食い潰さない可逆作業。**

---

## 1. 次セッションでやること（優先順）

### (A 済) 今回 closed（やり直さない）
- **C5 frame queue overflow（2026-07-13）**: 4ch/16.7Hz/20000frame クリーン完走。解＝viewport 残す＋histogram 別ウィンドウ。詳細 status.md §0 / `frame_queue_overflow_analysis.md`。
- **C1 pixel size（2026-06-23）**: 両対物 graticule 較正（25x=37.2/0.981・10x=44.85/1.182）。multi-objective 運用A 実証。contract 凍結。
- 既 closed: ①②R1C2C3C4・GUI v2・A-5。

### (spine) in-vivo シェイクダウン（`in_vivo_migration_runsheet.md`）
1. **preflight G1（C1）は PASS 済**（objRes 校正済・装着対物の objRes を yaml と照合）。
2. **preflight に C5・UF の新項が入った**（§2 参照）。
3. 残り preflight: **G2** EMI 床／**G3** sync・injector arm（`framesPerSlice=Inf`・WG Remove・dry-fire #501・**UF 投入検証**）／**G4** fluidics／**G5** animal／**G6** disk・naming。
4. 取得順（runsheet §2）: 1Hz raster ref → 持続 ALS（recorder Auto-Start→scan→injector #501 自動→stop 2-3s 余白）→ N run。
5. per-grab QC（runsheet §3）: `diag_ttl`→`als_inject_align`→`sweep_quality`→`make_trigger_sync v0.3.0` validate。

### (B) 動物不要 de-risk（並行・主にオフライン/解析側）
6. **figure metadata 由来化（A-4）**: `--px-per-um 1.1` 廃止 → dump の objectiveResolution/um_per_px 由来へ。
7. **QC guard**: `objectiveResolution != 15` assert ＋ `objective_calibration.yaml` 期待値突合。
8. **behavior**: mains 接地対策 ＋ treadmill speed/dir デコードのベンチ確認。
9. **コード配置移送**（figure 群を解析 `src/ivwib/viz/` へ）。
10. **ALS CNR phantom** ／ overlay 実データ検証。

### (C) systemic-D2O 不可逆前ゲート（**今回のゲートではない**）
- awake/vasomotion-intact・plasma tracer ref・vessel-type ID・fast-SRS feasibility。

---

## 2. 実機前チェック（preflight）

### ★ 取得前 SOP（2026-07-14 確定・コード化済み）

```matlab
% 1) 起動時（hSI.startUpScript = 'rigStartup' にしておけば自動）
rigStartup();            % 描画 off / striping / logFramesPerFile=Inf / feedback off

% 2) injector を使う日だけ（opt-in。使わない人には刺さらない）
injectorEnable();        % UF 3件を登録＋検証
%    → syncControlPanel で着弾 cycle# を入力 → Apply & Arm
%    → 大きい N では R(Hz) を下げる（buffer = N × cycle × R）

% 3) grab 直前に必ず（意図と実際を突き合わせ、FAIL なら撮らない）
preflight(true);         % injector を使う日／使わない日は preflight(false)

% 4) 使い終わったら
injectorDisable();       % UF を消す（他ユーザが意図せず撃たないため）
```

**本番 raster 設定**: 12.06Hz・`pixelBinFactor=11`・`enableScanfieldDisplays=false`・
`stripingEnable=true`・save 4ch・zoom×3（**1.308 µm/px**・FOV 167µm）。**3 run クリーン**。

**grab 中の禁止事項**
- **window に触らない・設定を変えない**（UI イベントが main thread に割り込む）
- **viewport を消さない**（`hSelectedViewport` 空 → 毎フレーム例外 → 即 overflow）
- **arm 後に scan rate を変えない**（buffer の遅延は「秒」で焼かれる → 着弾が無警告でずれる。
  変えたら **Apply & Arm で再 arm**）

**警告 ≠ overflow**
- `Frame processing may be too slow` のみ → **frame 喪失なし・続行可**
- `Frame queue overflow` → **frame 喪失・そのデータは破棄**

**property を set したら必ず読み返して検証**（`channelDisplay` は黙って無視される）。

### 既存
- **C1（対物切替）**: copyfile で `named→default` → `hCS.load()`。装着対物の `hSI.objectiveResolution` を `objective_calibration.yaml` と照合（指紋 hCSMicron 対角=1/objRes：25x=0.0269/10x=0.0223）。**MDF `classDataFileName` は default 固定**。
- **behavior 接地**: 無動物 scanner-OFF/ON で `emi_quant` → mains 床確認。
- **WG 'TrigLegato130-2' を Resource Config で Remove**（D3.2 解放）→ DoTask。
- **ALS**: Optimize 不可 → Reset Waveform → Calibrate + Test。
- **取得長**: `framesPerSlice`（ALS=cycle 数）を `Inf`。raster 切替時は再設定。
- **Data Recorder**: 5000Hz・Auto Start ON・**stop は grab 後 2-3s 余白**。AI7→Legato130_TTL・AI6→frame_clock・AI4→treadmill_dir・AI5→treadmill_speed。
- **injector（DoTask v4）**: 配線不変。GUI v2 で着弾 cycle# 直接入力（内部 N=target−1）→ armed 中変更は Apply&Arm（STALE バナー）。
- **SI 起動中 `clear functions`/`clear all` 厳禁**。flush は `clear <関数名>` のみ。
- **取得直後 QC**: `diag_ttl`→`als_inject_align`→`sweep_quality`。env=`mcd-quicklook`。

---

## 3. 既に閉じた（やり直さない）

- **C5 frame queue overflow**（07-13）: per-frame MATLAB 処理律速。viewport 残す＋histogram 別窓で 4ch/16.7Hz/20000 完走。
- **ゲート①②・R1**（06-12/18/19）: framesPerSlice=Inf／DoTask v4 fixed-frame（inject #501 不変）／make_trigger_sync 単一正本。
- **C2 behavior 契約**（06-20）: schema 0.3.0 `recorded_channels`・実 ALS VALID。
- **C3 recorder 末尾切れ**（06-20）: stop 2-3s 余白で 1000/1000。
- **C4 behavior EMI**（06-20）: mains 50Hz 主体（scanner 副次）。
- **GUI v2**（06-20）: target-cycle 直接入力・STALE+Apply&Arm・cycle auto-track。
- **C1 pixel size**（06-23）: 両対物 graticule・multi-objective 運用A 実証。

---

## 4. 未決 / 繰越

### C5 の残件（overflow は解消済・以下は「余裕を作る」ための最適化）
- **警告そのものの解消**（現状 overflow せずとも天井際＝余裕ゼロ）:
  - **MROI で per-frame の pixel 数を削る**（radial front なら血管周囲のみ＝科学的にも合理的・**最有望**）
  - `hSI.hDisplay.renderer`（現 `'auto'`）を軽いものへ変えられるか
  - histogram を**完全に閉じる**手段の有無（現状「別ウィンドウ化」が到達点）
  - `channelSave`/`channelDisplay` の**連動を外す**方法があるか（あれば描画だけ削れて大幅に楽になる）
- **天井の定量**: 現設定（4ch・histogram 分離）で **何 Hz まで完走するか**。16.7Hz は PASS、**20/25Hz は未測**。
- **resonant 可否**: 天井は scan 速度でなく per-frame 処理なので「resonant だから不可」とは言えない。ただし**未検証**。

### その他
- **injector GUI 改善（未着手）**: `R_Hz` → samples/cycle 化（buffer が O(N) になり scan 速度に自動追従）／buffer MB readout ＋ 閾値警告／acquisition 中の timer 停止。
- **behavior**: mains 接地対策（rig）／speed-dir デコードのベンチ確認。
- **A-4 / QC guard / 配置移送 / ALS CNR phantom**（B）。
- **(C) 据え置きゲート**: awake/vasomotion-intact・plasma tracer ref・vessel-type ID・fast-SRS。
- **doc 裁定（保留・要 Taka）**: Track-M vs Track-W 優先序列 flip。
- 投与を cycle 内の特定 line/位置に当てる N 小数オフセット（現状 cycle 境界）。

---

## 関連ドキュメント

- 優先順位の正: `in_vivo_water_imaging_brain/docs/strategy_roadmap.md`
- 取得側 status: `docs/status.md`
- **C5 詳細: `docs/frame_queue_overflow_analysis.md`**（機序・罠・運用 SOP）
- runsheet: `docs/in_vivo_migration_runsheet.md`
- 同期設計: `docs/sync_architecture.md`（§3.5 v4 DoTask）／配線: `docs/vdaq_io_map.yaml`
- 内部仕様: `docs/scanimage_vdaq_internals.md`
- 契約 schema: `schemas/trigger_sync.schema.json`（v0.3.0）
- C1 contract: `contracts/c1_pixel_size/{c1_25xOlympus_ref.json, c1_10xThorlabs_TL10X2P_ref.json, objective_calibration.yaml}`
- UF/GUI: `src/matlab/{syncArmStart,syncDisarm,syncControlPanel}.m`（v4＋GUI v2・STALE に cycle period 比較を追加）
- 運用コード: `src/matlab/{rigStartup,injectorEnable,injectorDisable,preflight}.m`（2026-07-14 新規）
- ツール: `src/python/{datarecorder_loader,als_loader,make_trigger_sync,als_inject_align,diag_ttl,sweep_quality,qc_core,qc_dashboard,dump_si_metadata,emi_quant}.py`
