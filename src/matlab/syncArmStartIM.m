function syncArmStartIM(src, evt, varargin)
% syncArmStartIM (v1) — Narishige IM-300 fixed-cycle trigger (ACTIVE-LOW).
% =========================================================================
% SEPARATE from syncArmStart (v4 / Legato / D3.2) BY DESIGN.
%   Gate (2) (deterministic fixed-frame injection) is CLOSED against the v4
%   Legato path. This file adds the IM-300 as an INDEPENDENT task on a
%   different line so that v4 is not edited and gate (2) is not reopened.
%   Once the IM-300 mini-gate passes (>=3 runs, landing cycle invariant),
%   merging both channels into ONE multi-channel DoTask can be considered
%   as a deliberate, separately-validated change.
%
% DEVICE: Narishige IM-300 external trigger input = TTL, NEGATIVE LOGIC
%   (behaves like the footswitch: the falling edge fires it). Therefore this
%   task idles HIGH and pulses LOW -- the INVERSE of the v4 Legato channel.
%   Air puff vs injection is set on the IM-300 front panel (pressure /
%   duration / mode). vDAQ only decides WHEN. One line serves both.
%
% MECHANISM (identical to v4 except polarity + line + appdata keys):
%   addChannel('D3.3','imTrig',1)         % idle HIGH (active-low device)
%   convertToBufferedTask()               % on-demand -> buffered (REQUIRED)
%   sampleRate = R_Hz  (property)         % cfgSampClkTiming() throws 'not done'
%   sampleMode      = 'finite'
%   samplesPerTrigger = nSamp
%   writeOutputBuffer([ones; zeros; ones]) % HIGH .. LOW(fire) .. HIGH
%   cfgDigEdgeStartTrig('/vDAQ0/D2.2')    % same frame-clock T-split as v4
%   start()                               % arm; latches FIRST D2.2 edge
%
%   Pulse lands at ALS cycle N because the buffer's leading HIGH samples
%   encode N*cycle_period of delay at R_Hz; the start trigger latches cycle 0.
%   N = target_cycle - 1  (same convention as v4).
%
% PREREQS (ONCE, by hand):
%   (1) Wiring: D3.3 -> T -> IM-300 external input + AI9 (Data Recorder
%       loopback, dataset 'IM300_TTL'). Same pattern as D3.2->AI7 for Legato.
%   (2) D3.3 must not be claimed by a Waveform Generator in Resource Config.
%   (3) Confirm the IM-300 accepts the pulse width (see pulse_width_s below):
%       it is edge-triggered, but needs a minimum recognizable LOW duration.
%
% REGISTER: acqModeStart -> syncArmStartIM ; acqAbort+acqDone -> syncDisarmIM.
%   frameAcquired stays EMPTY (per sync_architecture.md rule 1).
%
% SAFETY: on any failure the line is left/returned HIGH (idle = not firing),
%   so a partially-constructed task cannot leave the injector asserted.
%
% TUNING: edit syncParamsIM() OR override at runtime:
%   setappdata(0,'sync_im_params', struct('N',500,'pulse_width_s',0.02))
% =========================================================================
    APPKEY = 'sync_im_task';
    try
        p = syncParamsIM();

        % --- clean up any stale task (re-construct each run) -----------------
        old = getappdata(0, APPKEY);
        if ~isempty(old) && isvalid(old)
            try, old.abort(); catch, end
            try, delete(old);  catch, end
        end
        setappdata(0, APPKEY, []);

        % --- hDAQ ------------------------------------------------------------
        hDAQ = i_getVdaqIM(p.daq_name);

        % --- pulse buffer (INVERTED vs v4: idle HIGH, fire LOW) --------------
        lead = round(p.N * p.cycle_period_s * p.R_Hz);   % delay to cycle N
        low  = round(p.pulse_width_s * p.R_Hz);          % LOW width = the trigger
        tail = round(p.tail_s * p.R_Hz);                 % ends buffer HIGH (idle)
        assert(low >= 1, ['[syncIM] pulse_width_s too short for R_Hz ' ...
                          '(rounds to 0 samples)']);
        pulseVec = [ones(lead,1); zeros(low,1); ones(tail,1)];
        nSamp = numel(pulseVec);

        % --- construct + arm --------------------------------------------------
        hT = dabs.vidrio.ddi.rdi.DoTask.createDoTask(hDAQ, 'imTrig');
        hT.addChannel(p.do_chan, 'imTrig', 1);    % idle HIGH (active-low device)
        hT.convertToBufferedTask();               % on-demand -> buffered (required)
        hT.sampleRate = p.R_Hz;                   % rate via property
        hT.sampleMode = 'finite';                 % override continuous default
        hT.samplesPerTrigger = nSamp;             % one playback per trigger
        hT.writeOutputBuffer(pulseVec);
        hT.cfgDigEdgeStartTrig(p.trigger_term);   % edge rising (default prop)
        hT.start();                               % arm: waits for D2.2

        % --- persist handle + params actually used ---------------------------
        setappdata(0, APPKEY, hT);
        setappdata(0, 'sync_im_armed', struct( ...
            'N', p.N, 'R_Hz', p.R_Hz, 'cycle_period_s', p.cycle_period_s, ...
            'pulse_width_s', p.pulse_width_s, 'nSamp', nSamp, ...
            'sampleMode', char(hT.sampleMode), 'polarity', 'active-low', ...
            'trigger_term', p.trigger_term, 'do_chan', p.do_chan, ...
            't_arm', datestr(now,'yyyy-mm-dd HH:MM:SS')));

        fprintf(['[syncIM] armed IM-300 DoTask on %s (%s, ACTIVE-LOW), trig %s/%s, ' ...
                 'target cycle #%d (N=%d, cyc %.4f ms, R=%.0f Hz, nSamp=%d, ' ...
                 'LOW %.0f ms @ ~%.3fs)\n'], ...
                 p.do_chan, char(hT.sampleMode), p.trigger_term, ...
                 string(hT.startTriggerEdge), p.N+1, p.N, p.cycle_period_s*1e3, ...
                 p.R_Hz, nSamp, p.pulse_width_s*1e3, lead/p.R_Hz);
    catch ME
        % leave the line idle-HIGH so a failed arm cannot assert the injector
        try
            hT = getappdata(0, APPKEY);
            if ~isempty(hT) && isvalid(hT)
                try, hT.abort(); catch, end
                try, hT.setChannelOutputValues(1); catch, end
                try, delete(hT); catch, end
            end
            setappdata(0, APPKEY, []);
        catch, end
        fprintf(2, '[syncIM] IM-300 DoTask ARM FAILED: %s\n', ME.message);
        if ~isempty(ME.stack)
            fprintf(2, '         at %s line %d\n', ME.stack(1).name, ME.stack(1).line);
        end
    end
end

% =========================================================================
function p = syncParamsIM()
% Defaults. cycle_period_s is auto-read from the LIVE hSI ALS cycle
% (hRoiManager.scanFramePeriod, via alsCyclePeriodS) -- same single source of
% truth as v4. Override any field via setappdata(0,'sync_im_params',struct(...)).
    live_cyc = alsCyclePeriodS([], 8.0e-3);      % live ALS cycle [s]; fallback 8 ms
    p = struct( ...
        'daq_name',       'vDAQ0',          ...
        'do_chan',        'D3.3',           ...  % D3 = Outputs Only; D3.2 = Legato (do not touch)
        'trigger_term',   '/vDAQ0/D2.2',    ...  % frame-clock T-split (rising) -- shared with v4
        'cycle_period_s', live_cyc,         ...  % auto from hSI.hRoiManager.scanFramePeriod
        'N',              500,              ...  % target ALS cycle - 1
        'R_Hz',           1e5,              ...  % DoTask sample clock
        'pulse_width_s',  0.02,             ...  % LOW width [s]; VERIFY min width IM-300 accepts
        'tail_s',         0.05);                 % return-to-idle(HIGH) margin
    ov = getappdata(0, 'sync_im_params');
    if ~isempty(ov) && isstruct(ov)
        f = fieldnames(ov);
        for k = 1:numel(f), p.(f{k}) = ov.(f{k}); end
    end
    % guard: never let a stale override silently mistime the injection
    if abs(p.cycle_period_s - live_cyc) > 0.01*live_cyc
        warning(['[syncIM] cycle_period override %.4f s != live hSI %.4f s ' ...
                 '(N=%d will land at the OVERRIDE timing)'], ...
                 p.cycle_period_s, live_cyc, p.N);
    end
    % guard: D3.2 belongs to the Legato v4 path (closed gate) -- refuse to share
    assert(~strcmpi(p.do_chan, 'D3.2'), ...
        ['[syncIM] do_chan D3.2 is the Legato v4 line (gate 2, closed). ' ...
         'Use D3.3 for the IM-300.']);
end

% =========================================================================
function hDAQ = i_getVdaqIM(name)
    rs = dabs.resources.ResourceStore();
    hDAQ = rs.filterByName(name);             % returns vDAQR1
    if iscell(hDAQ), if ~isempty(hDAQ), hDAQ = hDAQ{1}; end; end
    if isempty(hDAQ)                          % fallback: borrow from a WG
        try
            wgs = rs.filterByClass('dabs.generic.WaveformGenerator');
            if ~isempty(wgs), hDAQ = wgs{1}.hDAQ; end
        catch, end
    end
    assert(~isempty(hDAQ), '[syncIM] vDAQ "%s" not found.', name);
end
