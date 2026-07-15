function injectorEnable()
% injectorEnable — injector（DoTask v4）を使う日だけ叩く明示的な opt-in。
% =========================================================================
% WHY opt-in: rig は共有。injector を使わないユーザ／使わない日が普通にある。
%   UF を常時 on にすると、使わない人にまで injector が刺さる（＝意図せず撃たれる）。
%   逆に、使う日に UF が無いと「無警告で撃たれないまま撮り切る」（2026-07-13 に実発生）。
%   → enable/disable を明示 + preflight(useInjector) が両方向の食い違いを検出する。
%
% UF は SI 再起動で消える（永続化しない方針）。使う日は毎起動でこれを叩く。
%
% 使い方:
%   injectorEnable();            % UF 3件を登録・検証
%   preflight(true);             % 意図（使う）と実際（UF あり）の一致を確認
% =========================================================================
    hSI = evalin('base', 'hSI');

    hSI.hUserFunctions.userFunctionsCfg = struct( ...
        'EventName',   {'acqModeStart', 'acqAbort',   'acqDone'},    ...
        'UserFcnName', {'syncArmStart',  'syncDisarm', 'syncDisarm'}, ...
        'Arguments',   {{},              {},           {}},           ...
        'Enable',      {true,            true,         true});

    % --- read-back verify -----------------------------------------------
    cfg = hSI.hUserFunctions.userFunctionsCfg;
    assert(numel(cfg) == 3 && all([cfg.Enable]), ...
        '[injectorEnable] UF の登録に失敗（%d 件）', numel(cfg));

    fprintf(2, '[injector] ENABLED — acqModeStart で自動 arm します\n');
    disp(struct2table(cfg));
    fprintf(['[injector] 次: syncControlPanel で着弾 cycle# を入力 → Apply & Arm\n' ...
             '           大きい N では R(Hz) を下げて buffer を縮めること\n' ...
             '           （buffer = N x cycle_period x R。N=3000/R=1e5 で ~144MB）\n']);
end
