function ok = preflight(useInjector)
% preflight(useInjector) — grab 前の go/no-go ゲート（紙のチェックリストでなく assert）。
% =========================================================================
% WHY: 人間の注意力に依存する運用は必ず破れる。2026-07-13 に実際に踏んだ罠:
%   - UF が SI 再起動で消え、injector が無警告で撃たれないまま撮り切った
%   - property の set が黙って無視され、効いていないのに効いたと思い込んだ
%   → 「意図」を引数で宣言させ、「実際」と突き合わせて、食い違えば止める。
%
% 使い方:
%   preflight(true)    % injector を使う日
%   preflight(false)   % 使わない日
%
% useInjector=false なのに UF が残っていれば FAIL（意図せず撃たれるのを防ぐ）。
% useInjector=true なのに UF が無ければ FAIL（撃たれないまま撮るのを防ぐ）。
% =========================================================================
    arguments
        useInjector (1,1) logical
    end

    hSI = evalin('base', 'hSI');
    fails = {};

    % ===== 1. injector: 意図 vs 実際（両方向）==============================
    cfg   = hSI.hUserFunctions.userFunctionsCfg;
    hasUF = numel(cfg) == 3 && all([cfg.Enable]);

    if useInjector && ~hasUF
        fails{end+1} = ['injector を使う設定だが UF が無い（SI 再起動で消える）。' ...
                        ' → injectorEnable() を実行'];
    elseif ~useInjector && hasUF
        fails{end+1} = ['injector を使わない設定なのに UF が残っている（意図せず撃たれる）。' ...
                        ' → injectorDisable() を実行'];
    end

    % ===== 2. injector: armed 状態が現在の scan と整合しているか ===========
    % buffer の遅延は「秒」で焼かれている（N x cycle_period x R）。arm 後に
    % scan rate を変えると、同じ秒数が別の cycle 数を指す＝着弾がずれる。
    if useInjector
        a = getappdata(0, 'sync_v4_armed');
        if ~isempty(a) && isstruct(a) && isfield(a, 'cycle_period_s')
            live = hSI.hRoiManager.scanFramePeriod;
            if abs(a.cycle_period_s - live) > 0.01 * live
                fails{end+1} = sprintf(['armed cycle period %.4f s != live %.4f s ' ...
                    '(arm 後に scan rate を変えた)。→ Apply & Arm で再 arm'], ...
                    a.cycle_period_s, live);
            end
        end
    end

    % ===== 3. overflow 対策（2026-07-13 確定）==============================
    if hSI.hDisplay.enableScanfieldDisplays
        fails{end+1} = ['enableScanfieldDisplays=true → per-frame 描画が律速し ' ...
                        'frame queue overflow。→ rigStartup() か false に設定'];
    end

    % ===== 4. 対物 / pixel size（C1 契約）=================================
    % 装着対物の期待値。objective_calibration.yaml と突合すべき値。
    EXPECT_OBJRES = 37.2;      % 25x Olympus（10x Thorlabs なら 44.85）
    if abs(hSI.objectiveResolution - EXPECT_OBJRES) > 0.1
        fails{end+1} = sprintf(['objectiveResolution = %.2f (expected %.2f) ' ...
            '→ 対物と classData の不一致。15 なら未較正'], ...
            hSI.objectiveResolution, EXPECT_OBJRES);
    end

    % ===== 5. 記録 ch ====================================================
    if ~isequal(hSI.hChannels.channelSave(:)', [1 2 3 4])
        fails{end+1} = sprintf('channelSave = %s (expected [1 2 3 4])', ...
                               mat2str(hSI.hChannels.channelSave(:)'));
    end

    % ===== 6. idle であること ============================================
    if ~strcmpi(hSI.acqState, 'idle')
        fails{end+1} = sprintf('acqState = %s（idle でない）', hSI.acqState);
    end

    % ===== 判定 ==========================================================
    ok = isempty(fails);
    fprintf('\n================ PREFLIGHT ================\n');
    fprintf('  injector      : %s\n', i_yn(useInjector));
    fprintf('  UF registered : %s\n', i_yn(hasUF));
    fprintf('  scanFrameRate : %.3f Hz  (cycle %.2f ms)\n', ...
            hSI.hRoiManager.scanFrameRate, hSI.hRoiManager.scanFramePeriod * 1e3);
    fprintf('  objectiveRes  : %.2f\n', hSI.objectiveResolution);
    fprintf('  channelSave   : %s\n', mat2str(hSI.hChannels.channelSave(:)'));
    fprintf('  display       : scanfieldDisplays=%s striping=%s\n', ...
            i_yn(hSI.hDisplay.enableScanfieldDisplays), ...
            i_yn(hSI.hScan2D.stripingEnable));
    fprintf('-------------------------------------------\n');
    if ok
        fprintf(2, '  PASS — grab して OK\n');
        fprintf(['  注意: grab 中は window に触らない・設定を変えない\n' ...
                 '        （UI イベントが main thread に割り込み overflow を誘発）\n']);
    else
        fprintf(2, '  FAIL (%d)\n', numel(fails));
        for k = 1:numel(fails)
            fprintf(2, '   [%d] %s\n', k, fails{k});
        end
    end
    fprintf('===========================================\n\n');
end

% =========================================================================
function s = i_yn(tf)
    if tf, s = 'YES'; else, s = 'no'; end
end
