from worker.parsers.ofx_parser import OfxParser

class Parser:
    def __init__(self):
        ofx_parser = OfxParser()
        self.parsers = {
            "ofx": ofx_parser,
            "qfx": ofx_parser,
            #"yml": AccountMappingParser()
        }

    def parse(self, file_path):
        extension = file_path.lower().split(".")[-1]

        parser = self.parsers.get(extension)

        if not parser:
            raise ValueError(f"No parser available for .{extension} files")
        
        return parser.parse(file_path)