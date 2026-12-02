function syncDisarmIM(src, evt, varargin)
% syncDisarmIM (v1) — stop/abort + drive D3.3 HIGH + delete the IM-300 DoTask.
% =========================================================================
% Pairs with syncArmStartIM (v1). Register on acqAbort AND acqDone.
% ALS-safe (never touches scannerset/linePeriod). Re-creating the task each
% acqModeStart avoids stale handles, so here we fully tear it down.
%
% POLARITY: the IM-300 is ACTIVE-LOW, so the safe/defined resting state is
%   HIGH (= not firing). This is the INVERSE of syncDisarm (v4/Legato), which
%   leaves D3.2 LOW. Driving this line low on teardown would fire the injector.
%   Note: tristating is NOT used as a fallback here -- a floating line on an
%   active-low input can read as LOW. If the explicit HIGH write fails we say
%   so loudly rather than silently tristating.
% =========================================================================
    APPKEY = 'sync_im_task';
    try
        hT = getappdata(0, APPKEY);
        if isempty(hT) || ~isvalid(hT)
            setappdata(0, APPKEY, []);
            fprintf('[syncIM] disarm: no live DoTask (already clean)\n');
            return;
        end

        try, hT.stop();  catch, end     % graceful if it already completed
        try, hT.abort(); catch, end     % force if still armed/waiting

        % leave the line in a defined IDLE state = HIGH (active-low device)
        ok = true;
        try
            hT.setChannelOutputValues(1);
        catch
            ok = false;
        end
        if ~ok
            fprintf(2, ['[syncIM] WARNING: could not drive D3.3 HIGH on disarm. ' ...
                        'Line state undefined -- verify the IM-300 did not fire.\n']);
        end

        try, delete(hT); catch, end
        setappdata(0, APPKEY, []);
        if ok
            fprintf('[syncIM] disarmed IM-300 DoTask (line HIGH = idle)\n');
        end
    catch ME
        fprintf(2, '[syncIM] IM-300 DoTask DISARM FAILED: %s\n', ME.message);
        try, setappdata(0, APPKEY, []); catch, end
    end
end
