function injectorDisable()
% injectorDisable — injector を使わない状態に戻す明示的な opt-out。
% =========================================================================
% WHY: UF が残ったまま他ユーザが grab すると、意図せず D3.2 が撃たれる。
%   saline ならまだしも、薬液が入っていれば事故。使い終わったら必ず落とす。
%
% 使い方:
%   injectorDisable();     % 生きた task を落とし、UF を空にする
%   preflight(false);      % 意図（使わない）と実際（UF なし）の一致を確認
% =========================================================================
    hSI = evalin('base', 'hSI');

    % --- 生きている DoTask を確実に落とす（線は LOW へ）--------------------
    try
        syncDisarm([], []);
    catch ME
        fprintf(2, '[injector] disarm 時の警告: %s\n', ME.message);
    end

    % --- UF を空にする ----------------------------------------------------
    hSI.hUserFunctions.userFunctionsCfg = struct( ...
        'EventName', {}, 'UserFcnName', {}, 'Arguments', {}, 'Enable', {});

    % --- read-back verify -------------------------------------------------
    cfg = hSI.hUserFunctions.userFunctionsCfg;
    assert(isempty(cfg), '[injectorDisable] UF の消去に失敗（%d 件残存）', numel(cfg));

    fprintf('[injector] disabled — UF なし。D3.2 は撃たれません。\n');
end
