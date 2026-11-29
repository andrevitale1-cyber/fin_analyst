import { metadataFor, pageFor, staticParamsFor } from "@/components/PublicAnalysisPage";

export const dynamicParams = false;
export const generateStaticParams = staticParamsFor("call");
export const generateMetadata = metadataFor("call");
export default pageFor("call");
