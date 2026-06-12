#import <AppKit/AppKit.h>
#import <Foundation/Foundation.h>
#import <Vision/Vision.h>

static NSDictionary *ResultForPath(NSString *path) {
    NSMutableArray *lines = [NSMutableArray array];
    VNRecognizeTextRequest *request = [[VNRecognizeTextRequest alloc] initWithCompletionHandler:^(VNRequest *request, NSError *error) {
        if (error) {
            return;
        }
        NSArray<VNRecognizedTextObservation *> *observations = request.results;
        for (VNRecognizedTextObservation *observation in observations) {
            VNRecognizedText *candidate = [[observation topCandidates:1] firstObject];
            if (!candidate) {
                continue;
            }
            CGRect box = observation.boundingBox;
            [lines addObject:@{
                @"text": candidate.string ?: @"",
                @"confidence": @(candidate.confidence),
                @"x": @(box.origin.x),
                @"y": @(box.origin.y),
                @"width": @(box.size.width),
                @"height": @(box.size.height)
            }];
        }
    }];
    request.recognitionLevel = VNRequestTextRecognitionLevelAccurate;
    request.usesLanguageCorrection = NO;
    request.recognitionLanguages = @[@"zh-Hans", @"en-US"];

    NSURL *url = [NSURL fileURLWithPath:path];
    VNImageRequestHandler *handler = [[VNImageRequestHandler alloc] initWithURL:url options:@{}];
    NSError *error = nil;
    BOOL ok = [handler performRequests:@[request] error:&error];
    if (!ok) {
        return @{@"path": path, @"ok": @NO, @"error": error.localizedDescription ?: @"ocr_failed", @"text": @"", @"lines": @[]};
    }

    [lines sortUsingComparator:^NSComparisonResult(NSDictionary *a, NSDictionary *b) {
        double ay = [a[@"y"] doubleValue];
        double by = [b[@"y"] doubleValue];
        if (fabs(ay - by) > 0.012) {
            return ay > by ? NSOrderedAscending : NSOrderedDescending;
        }
        double ax = [a[@"x"] doubleValue];
        double bx = [b[@"x"] doubleValue];
        return ax < bx ? NSOrderedAscending : (ax > bx ? NSOrderedDescending : NSOrderedSame);
    }];

    NSMutableArray *texts = [NSMutableArray array];
    for (NSDictionary *line in lines) {
        NSString *text = line[@"text"];
        if (text.length) {
            [texts addObject:text];
        }
    }

    return @{
        @"path": path,
        @"ok": @YES,
        @"error": @"",
        @"text": [texts componentsJoinedByString:@"\n"],
        @"lines": lines
    };
}

int main(int argc, const char * argv[]) {
    @autoreleasepool {
        NSMutableArray *results = [NSMutableArray array];
        for (int i = 1; i < argc; i++) {
            NSString *path = [NSString stringWithUTF8String:argv[i]];
            [results addObject:ResultForPath(path)];
        }

        NSError *error = nil;
        NSData *data = [NSJSONSerialization dataWithJSONObject:results options:NSJSONWritingPrettyPrinted error:&error];
        if (!data) {
            fprintf(stderr, "%s\n", error.localizedDescription.UTF8String);
            return 1;
        }
        fwrite(data.bytes, 1, data.length, stdout);
        fputc('\n', stdout);
    }
    return 0;
}
