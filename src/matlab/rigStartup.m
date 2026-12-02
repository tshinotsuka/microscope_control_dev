function rigStartup()
% rigStartup — SI 起動時の決定論的ベースライン設定（injector は含まない）
% =========================================================================
% WHY: SI は再起動のたびに設定・UF が消える。それを「永続化（state）」でなく
%   「起動スクリプト（code）」で毎回入れ直す。git 管理・レビュー可能・revert 可能。
%   objectiveResolution/classData の state drift に刺された教訓（2026-06-23）。
%
% 使い方（MDF or console で 1 回だけ設定・以後は自動）:
%   hSI.startUpScript = 'rigStartup';
%
% ★ injector（UF）はここに入れない。使わないユーザ／使わない日が普通にあるため。
%   使う日だけ injectorEnable() を叩く（opt-in）。preflight(useInjector) が両方向を守る。
%
% 2026-07-13 確定の overflow 対策を含む（frame_queue_overflow_analysis.md）:
%   enableScanfieldDisplays=false が「正しいノブ」。channelDisplay ではない
%   （channelDisplay は Receive 追従で下げられず、console set も黙って無視される）。
% =========================================================================
hSI = evalin('base', 'hSI');

% --- 描画: per-frame の MATLAB 処理律速を外す（overflow 対策の本丸）--------
hSI.hDisplay.enableScanfieldDisplays = false;   % 画像描画 off（記録は不変）
isLinear = strcmp(hSI.hScan2D.scanMode, 'linear');   % striping は galvo-galvo だけ
if isLinear
    hSI.hScan2D.stripingEnable       = true;    % 帯単位更新（scene 張り替え減）
end

% --- logging: per-frame の file open/close を無くす -----------------------
hSI.hScan2D.logFramesPerFile = Inf;

% --- raster: scanner feedback は不要（ALS 用）-----------------------------
hSI.hScan2D.recordScannerFeedback = false;

% --- read-back verify（今日の最大の教訓: set は黙って無視されることがある）--
i_verify('enableScanfieldDisplays', hSI.hDisplay.enableScanfieldDisplays, false);
if isLinear
    i_verify('stripingEnable',      hSI.hScan2D.stripingEnable,           true);
end
i_verify('logFramesPerFile',        hSI.hScan2D.logFramesPerFile,         Inf);
i_verify('recordScannerFeedback',   hSI.hScan2D.recordScannerFeedback,    false);

fprintf(['[rigStartup] baseline applied (injector NOT enabled).\n' ...
    '             injector を使う日は injectorEnable() を実行。\n' ...
    '             grab 前に必ず preflight(useInjector) を通すこと。\n']);
end

% =========================================================================
function i_verify(name, actual, expected)
% set が反映されたかを必ず読み返して検証する。
if ~isequal(actual, expected)
    error('[rigStartup] %s = %s (expected %s) — set が反映されていない', ...
        name, mat2str(actual), mat2str(expected));
end
end
