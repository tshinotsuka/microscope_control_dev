function im300_probe(mode, varargin)
% im300_probe — bench checks for the IM-300 line (D3.3) BEFORE any ALS run.
% =========================================================================
% Run these with the IM-300 connected but the pipette OUT of the prep (or the
% pressure line vented), and with AI9 on the Data Recorder so every pulse is
% logged the same way AI7 logs the Legato.
%
% USAGE
%   im300_probe('idle')            % assert idle state = HIGH, hold, confirm no fire
%   im300_probe('fire')            % single LOW pulse (default 20 ms) -> should fire once
%   im300_probe('fire', 0.005)     % try a 5 ms LOW  (minimum-width hunt)
%   im300_probe('low')             % PARK the line LOW (scope/DMM check only) -- see WARNING
%   im300_probe('clean')           % release any probe task, line back HIGH
%
% WHY THIS EXISTS
%   Two things are unverified for this device and must not be assumed:
%     (1) that the external input really is active-LOW on YOUR unit/cable
%     (2) the minimum LOW duration the IM-300 latches
%   'fire' answers both empirically. Start at 20 ms and walk down; the shortest
%   width that fires EVERY time (>=5/5) is the one to put in syncParamsIM.
%
% WARNING: 'low' parks the line in the ASSERTED state. On an active-low input
%   that is a held trigger. Use only with the device disconnected or vented,
%   and always follow with 'clean'.
% =========================================================================
    APPKEY = 'sync_im_probe';
    DO_CHAN = 'D3.3';
    if nargin < 1, mode = 'fire'; end

    switch lower(mode)
        case 'clean'
            i_release(APPKEY);
            fprintf('[probe] released; D3.3 left HIGH (idle)\n');
            return;

        case 'idle'
            hT = i_static(APPKEY, DO_CHAN, 1);
            fprintf(['[probe] D3.3 driven HIGH (idle). The IM-300 must NOT fire.\n' ...
                     '        If it fires now, the input is ACTIVE-HIGH and\n' ...
                     '        syncArmStartIM polarity must be inverted.\n' ...
                     '        Run im300_probe(''clean'') when done.\n']);

        case 'low'
            hT = i_static(APPKEY, DO_CHAN, 0);
            fprintf(['[probe] D3.3 driven LOW (ASSERTED). Scope/DMM check only.\n' ...
                     '        Run im300_probe(''clean'') immediately after.\n']);

        case 'fire'
            width = 0.020;
            if ~isempty(varargin), width = varargin{1}; end
            R = 1e5;
            i_release(APPKEY);
            hDAQ = i_getVdaq('vDAQ0');
            nLow  = round(width * R);
            assert(nLow >= 1, '[probe] width too short for R=%g Hz', R);
            vec = [ones(round(0.05*R),1); zeros(nLow,1); ones(round(0.05*R),1)];

            hT = dabs.vidrio.ddi.rdi.DoTask.createDoTask(hDAQ, 'imProbe');
            hT.addChannel(DO_CHAN, 'imProbe', 1);   % idle HIGH
            hT.convertToBufferedTask();
            hT.sampleRate = R;
            hT.sampleMode = 'finite';
            hT.samplesPerTrigger = numel(vec);
            hT.writeOutputBuffer(vec);
            hT.start();                              % software-timed: fires now
            setappdata(0, APPKEY, hT);
            fprintf(['[probe] single LOW pulse %.1f ms sent on %s.\n' ...
                     '        Expect: IM-300 fires ONCE; AI9 shows one clean\n' ...
                     '        HIGH->LOW->HIGH on the Data Recorder.\n' ...
                     '        Repeat 5x at this width before accepting it.\n'], ...
                     width*1e3, DO_CHAN);

        otherwise
            error('[probe] unknown mode "%s" (idle|fire|low|clean)', mode);
    end
end

% -------------------------------------------------------------------------
function hT = i_static(APPKEY, chan, val)
    i_release(APPKEY);
    hDAQ = i_getVdaq('vDAQ0');
    hT = dabs.vidrio.ddi.rdi.DoTask.createDoTask(hDAQ, 'imProbe');
    hT.addChannel(chan, 'imProbe', val);
    try, hT.setChannelOutputValues(val); catch, end
    setappdata(0, APPKEY, hT);
end

function i_release(APPKEY)
    hT = getappdata(0, APPKEY);
    if ~isempty(hT) && isvalid(hT)
        try, hT.abort(); catch, end
        try, hT.setChannelOutputValues(1); catch, end   % back to idle HIGH
        try, delete(hT); catch, end
    end
    setappdata(0, APPKEY, []);
end

function hDAQ = i_getVdaq(name)
    rs = dabs.resources.ResourceStore();
    hDAQ = rs.filterByName(name);
    if iscell(hDAQ), if ~isempty(hDAQ), hDAQ = hDAQ{1}; end; end
    assert(~isempty(hDAQ), '[probe] vDAQ "%s" not found.', name);
end
