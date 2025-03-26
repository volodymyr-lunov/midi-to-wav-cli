const { exec } = require("child_process");
const { ArgumentParser } = require("argparse");
const path = require("path");
const fs = require("fs");
const { Midi } = require("@tonejs/midi");

const parser = new ArgumentParser({
    description: "Convert MIDI files to WAV with normalization and correct length",
});

parser.add_argument("--files", {
    help: "List of MIDI files (space-separated, supports wildcards)",
    nargs: "+", // Accept multiple files
    required: true,
});

const soundfont = "/mnt/c/Users/Kraken/Downloads/YDP-GrandPiano-SF2-20160804/YDP-GrandPiano-20160804.sf2";

// Parse the arguments
const args = parser.parse_args();

const getMidiDuration = (midiFile) => {
    return new Promise((resolve, reject) => {
        try {
            const midiData = fs.readFileSync(midiFile);
            const midi = new Midi(midiData);
            const duration = midi.duration; // Duration in seconds
            resolve(duration);
        } catch (error) {
            reject(`Error parsing MIDI file for duration: ${error.message}`);
        }
    });
};

const getMidiOutputName = (midiFile) => {
    try {
        const midiData = fs.readFileSync(midiFile);
        const midi = new Midi(midiData);

        // Check for a title in the MIDI file's metadata
        const parsedName = midi.tracks.find(t => t.name.match(midi.name))?.name || midi.name || "unknown_title";
        const sanitizedParsedName = parsedName.replace(/[^\w\s-]/g, "_"); // Sanitize filename
        const originalFileName = path.basename(midiFile, path.extname(midiFile));
        return `${originalFileName} - ${sanitizedParsedName}.wav`;
    } catch (error) {
        console.error(`Error extracting title from MIDI file: ${error.message}`);
        // Fallback to the MIDI filename
        const originalFileName = path.basename(midiFile, path.extname(midiFile));
        return `${originalFileName} - unknown_title.wav`;
    }
};

const convertMidiToWav = async (midiFile, soundFontPath) => {
    const midiPath = path.resolve(midiFile);
    const outputFileName = getMidiOutputName(midiPath);
    const tempOutput = path.resolve(`${outputFileName.replace(".wav", "_temp.wav")}`);
    const outputPath = path.resolve(outputFileName);

    try {
        console.log(`Calculating duration for ${midiFile}...`);
        const midiDuration = await getMidiDuration(midiFile);

        console.log(`Converting ${midiPath} to temporary WAV...`);
        const convertCommand = `fluidsynth -ni ${soundFontPath} "${midiPath}" -F "${tempOutput}"`;
        await new Promise((resolve, reject) => {
            exec(convertCommand, (error, stdout, stderr) => {
                if (error) {
                    reject(`Error converting ${midiFile}: ${error.message}`);
                    return;
                }
                if (stderr) {
                    console.error(`FluidSynth Warning: ${stderr}`);
                }
                resolve();
            });
        });

        console.log(`Trimming ${tempOutput} to ${midiDuration} seconds...`);
        const trimCommand = `ffmpeg -y -i "${tempOutput}" -t ${midiDuration} -af loudnorm=I=-14:TP=-2:LRA=11 "${outputPath}"`;
        await new Promise((resolve, reject) => {
            exec(trimCommand, (error, stdout, stderr) => {
                if (error) {
                    reject(`Error trimming and normalizing ${midiFile}: ${error.message}`);
                    return;
                }
                if (stderr) {
                    console.error(`FFmpeg Warning: ${stderr}`);
                }
                resolve();
            });
        });

        console.log(`Normalized and trimmed audio saved as ${outputPath}`);

        fs.unlink(tempOutput, (unlinkErr) => {
            if (unlinkErr) {
                console.error(`Failed to delete temporary file: ${tempOutput}`);
            } else {
                console.log(`Temporary file ${tempOutput} deleted.`);
            }
        });
    } catch (err) {
        console.error(err);
    }
};

// Process each file
args.files.forEach((file) => {
    convertMidiToWav(file, soundfont);
});
